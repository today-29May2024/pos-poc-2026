import logging
import datetime
from contextlib import asynccontextmanager
from typing import List, Dict, Any, Optional

from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import select, update

from .database import engine, Base, SessionLocal, get_db
from .models import MenuItem, Table, Order, OrderItem
from .schemas import (
    MenuItemResponse, TableResponse, OrderResponse, OrderCreate,
    PrintReceiptPayload, MenuItemCreate
)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("pos-poc")

# WebSocket Connection Manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"New WebSocket client connected. Total clients: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket client disconnected. Total clients: {len(self.active_connections)}")

    async def broadcast(self, message: dict):
        logger.info(f"Broadcasting: {message}")
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception as e:
                logger.error(f"Failed to send message: {e}")

manager = ConnectionManager()

# Print Hub Queue Storage
print_queue: List[Dict[str, Any]] = []

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist
    Base.metadata.create_all(bind=engine)
    
    # Seed Initial Data
    db = SessionLocal()
    try:
        # Seed Tables (1 to 6)
        if db.query(Table).count() == 0:
            for i in range(1, 7):
                db.add(Table(number=i, status="Available"))
            db.commit()
            logger.info("Database initialized with 6 tables.")
            
        # Seed Menu Items (with low stock counts to easily test 86 alerts)
        if db.query(MenuItem).count() == 0:
            seed_items = [
                MenuItem(
                    name="Antigravity Burger",
                    base_price=12.50,
                    stock_count=5,
                    category="Burgers",
                    description="Customizable double beef patty burger with signature sauce."
                ),
                MenuItem(
                    name="Spicy Fried Chicken Sandwich",
                    base_price=11.00,
                    stock_count=8,
                    category="Sandwiches",
                    description="Crispy chicken breast, hot sauce, coleslaw, brioche bun."
                ),
                MenuItem(
                    name="Loaded Truffle Fries",
                    base_price=6.00,
                    stock_count=50,
                    category="Sides",
                    description="Golden fries, truffle oil, grated parmesan, parsley."
                ),
                MenuItem(
                    name="Craft Onion Rings",
                    base_price=5.50,
                    stock_count=3,
                    category="Sides",
                    description="Beer-battered onion rings with spicy ranch."
                ),
                MenuItem(
                    name="Fresh Lemonade",
                    base_price=3.50,
                    stock_count=40,
                    category="Drinks",
                    description="House-squeezed fresh lemons and cane sugar."
                ),
                MenuItem(
                    name="Double Chocolate Cookie",
                    base_price=4.00,
                    stock_count=2,
                    category="Desserts",
                    description="Warm cookie with molten fudge center."
                )
            ]
            db.add_all(seed_items)
            db.commit()
            logger.info("Database initialized with menu items.")
    except Exception as e:
        logger.error(f"Error seeding database: {e}")
    finally:
        db.close()
    yield

app = FastAPI(
    title="F&B API",
    description="FastAPI + SQLite WAL backend for F&B POS PoC",
    version="1.0.0",
    lifespan=lifespan
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # For POC simplicity. In production, restrict this.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------- WebSocket Endpoint -----------------
@app.websocket("/ws/table-updates")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # Send initial confirmation message
        await websocket.send_json({"type": "connection_established", "time": str(datetime.datetime.now())})
        while True:
            # Keep connection open and listen for messages if needed
            data = await websocket.receive_text()
            logger.info(f"Received from client WS: {data}")
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# ----------------- Menu Items API -----------------
@app.get("/api/menu", response_model=List[MenuItemResponse])
def get_menu(db: Session = Depends(get_db)):
    return db.query(MenuItem).all()

@app.post("/api/menu", response_model=MenuItemResponse)
def create_menu_item(item: MenuItemCreate, db: Session = Depends(get_db)):
    db_item = MenuItem(**item.model_dump())
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item

# ----------------- Table Management API -----------------
@app.get("/api/tables", response_model=List[TableResponse])
def get_tables(db: Session = Depends(get_db)):
    return db.query(Table).all()

class StatusUpdateRequest(BaseModel):
    status: str

@app.post("/api/tables/{table_id}/status", response_model=TableResponse)
async def update_table_status(table_id: int, payload: StatusUpdateRequest, db: Session = Depends(get_db)):
    valid_statuses = ["Available", "Ordered", "Check Printed", "Dirty"]
    if payload.status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of {valid_statuses}")
    
    table = db.query(Table).filter(Table.id == table_id).first()
    if not table:
        raise HTTPException(status_code=404, detail="Table not found")
    
    table.status = payload.status
    if payload.status == "Available":
        # Clear active order when reset to Available
        table.current_order_id = None
        
    db.commit()
    db.refresh(table)
    
    # Broadcast table update
    await manager.broadcast({
        "type": "table_update",
        "table": {
            "id": table.id,
            "number": table.number,
            "status": table.status,
            "current_order_id": table.current_order_id
        }
    })
    
    return table

# ----------------- Order API -----------------
@app.get("/api/orders/{order_id}", response_model=OrderResponse)
def get_order(order_id: int, db: Session = Depends(get_db)):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.post("/api/orders", response_model=OrderResponse)
async def create_order(payload: OrderCreate, db: Session = Depends(get_db)):
    table = db.query(Table).filter(Table.id == payload.table_id).first()
    if not table:
        raise HTTPException(status_code=404, detail="Table not found")
        
    # Create the Order
    order = Order(table_id=payload.table_id, status="Pending", total_amount=0.0)
    db.add(order)
    db.flush() # populate order.id
    
    total = 0.0
    for req_item in payload.items:
        menu_item = db.query(MenuItem).filter(MenuItem.id == req_item.menu_item_id).first()
        if not menu_item:
            raise HTTPException(status_code=404, detail=f"Menu item {req_item.menu_item_id} not found")
            
        if menu_item.stock_count < req_item.quantity:
            raise HTTPException(status_code=400, detail=f"Insufficient stock for {menu_item.name}. Stock left: {menu_item.stock_count}")
            
        # Calculate subtotal including sides
        item_subtotal = menu_item.base_price * req_item.quantity
        modifiers_dict = None
        if req_item.modifiers:
            modifiers_dict = req_item.modifiers.model_dump()
            sides_cost = sum(side["extra_price"] for side in modifiers_dict.get("sides", []))
            item_subtotal += sides_cost * req_item.quantity
            
        # Decrement stock count atomically
        menu_item.stock_count -= req_item.quantity
        db.add(menu_item)
        
        # Create Order Item
        order_item = OrderItem(
            order_id=order.id,
            menu_item_id=menu_item.id,
            quantity=req_item.quantity,
            modifiers=modifiers_dict,
            subtotal=item_subtotal
        )
        db.add(order_item)
        total += item_subtotal
        
        # 86 check
        if menu_item.stock_count <= 0:
            await manager.broadcast({
                "type": "item_86",
                "item_id": menu_item.id,
                "name": menu_item.name
            })
            
    order.total_amount = total
    table.current_order_id = order.id
    table.status = "Ordered"
    
    db.commit()
    db.refresh(order)
    
    # Broadcast table update
    await manager.broadcast({
        "type": "table_update",
        "table": {
            "id": table.id,
            "number": table.number,
            "status": table.status,
            "current_order_id": table.current_order_id
        }
    })
    
    return order

# ----------------- Real-time "86" Countdown Route -----------------
class OrderItemRequest(BaseModel):
    menu_item_id: int
    table_id: int

@app.post("/api/order/item")
async def order_single_item_countdown(payload: OrderItemRequest, db: Session = Depends(get_db)):
    """
    Atomic countdown route that decrements stock count by 1 and updates active order/table state.
    Sends global WebSocket warning when stock hits 0.
    """
    # Look up item
    menu_item = db.query(MenuItem).filter(MenuItem.id == payload.menu_item_id).first()
    if not menu_item:
        raise HTTPException(status_code=404, detail="Menu item not found")
        
    # Atomic/Pre-check stock count
    if menu_item.stock_count <= 0:
        raise HTTPException(status_code=400, detail=f"'{menu_item.name}' is already 86'ed (out of stock)")
        
    table = db.query(Table).filter(Table.id == payload.table_id).first()
    if not table:
        raise HTTPException(status_code=404, detail="Table not found")
        
    # Atomically decrement stock
    menu_item.stock_count -= 1
    db.add(menu_item)
    
    # 86 Warning check
    is_86ed = (menu_item.stock_count == 0)
    
    # Get or create active table order
    order = None
    if table.current_order_id:
        order = db.query(Order).filter(Order.id == table.current_order_id).first()
        
    if not order:
        order = Order(table_id=table.id, status="Pending", total_amount=0.0)
        db.add(order)
        db.flush()
        table.current_order_id = order.id
        
    # Update table status
    table.status = "Ordered"
    
    # Check if this item is already on the order (we'll group it)
    existing_item = db.query(OrderItem).filter(
        OrderItem.order_id == order.id,
        OrderItem.menu_item_id == menu_item.id
    ).first()
    
    if existing_item:
        existing_item.quantity += 1
        existing_item.subtotal += menu_item.base_price
        db.add(existing_item)
    else:
        new_item = OrderItem(
            order_id=order.id,
            menu_item_id=menu_item.id,
            quantity=1,
            modifiers={"sides": [], "exclusions": [], "custom_instructions": "Quick Tap Order"},
            subtotal=menu_item.base_price
        )
        db.add(new_item)
        
    order.total_amount += menu_item.base_price
    db.commit()
    db.refresh(order)
    db.refresh(table)
    db.refresh(menu_item)
    
    # WS Broadcasts
    if is_86ed:
        await manager.broadcast({
            "type": "item_86",
            "item_id": menu_item.id,
            "name": menu_item.name
        })
        
    await manager.broadcast({
        "type": "table_update",
        "table": {
            "id": table.id,
            "number": table.number,
            "status": table.status,
            "current_order_id": table.current_order_id
        }
    })
    
    return {
        "success": True,
        "message": f"Successfully registered 1x {menu_item.name}",
        "new_stock": menu_item.stock_count,
        "is_86ed": is_86ed,
        "table_status": table.status,
        "order_total": order.total_amount
    }

# ----------------- Print Hub Simulation -----------------
@app.post("/api/print")
async def mock_print_job(payload: PrintReceiptPayload):
    """
    Accepts receipt payload and logs a mock thermal receipt representing a physical printer queue.
    """
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Format receipt text block
    receipt_lines = []
    receipt_lines.append("==========================================")
    receipt_lines.append("                 F&B POS                  ")
    receipt_lines.append("             SIMULATED TICKET             ")
    receipt_lines.append("==========================================")
    receipt_lines.append(f"Table Number:   {payload.table_number:<20}")
    receipt_lines.append(f"Order ID:       {payload.order_id:<20}")
    receipt_lines.append(f"Timestamp:      {timestamp:<20}")
    receipt_lines.append(f"Payment Method: {payload.payment_method:<20}")
    receipt_lines.append("------------------------------------------")
    receipt_lines.append(f"{'Qty & Item':<28} {'Subtotal':>12}")
    
    for item in payload.items:
        qty = item.get("quantity", 1)
        name = item.get("name", "Unknown Item")
        subtotal = item.get("subtotal", 0.0)
        receipt_lines.append(f"{qty}x {name:<24} ${subtotal:>10.2f}")
        
        # Display modifiers if present
        mods = item.get("modifiers")
        if mods:
            if isinstance(mods, dict):
                # Sides
                for side in mods.get("sides", []):
                    receipt_lines.append(f"  + Side: {side.get('name')} (+${side.get('extra_price', 0.0):.2f})")
                # Exclusions
                for excl in mods.get("exclusions", []):
                    receipt_lines.append(f"  - Exclude: {excl}")
                # Custom inst
                inst = mods.get("custom_instructions")
                if inst:
                    receipt_lines.append(f"  * Note: {inst}")
                    
    receipt_lines.append("------------------------------------------")
    receipt_lines.append(f"{'TOTAL AMOUNT':<28} ${payload.total_amount:>10.2f}")
    receipt_lines.append("==========================================")
    receipt_lines.append("        Thank you for dining with us!      ")
    receipt_lines.append("==========================================")
    
    receipt_text = "\n".join(receipt_lines)
    
    # Log to logger (represents printing)
    logger.info(f"\n[THERMAL PRINTER QUEUE - TCP/IP ACTIVE]\n{receipt_text}")
    
    # Save to print queue list and local print log file
    job = {
        "timestamp": timestamp,
        "table_number": payload.table_number,
        "order_id": payload.order_id,
        "total_amount": payload.total_amount,
        "payment_method": payload.payment_method,
        "receipt_text": receipt_text
    }
    print_queue.insert(0, job)
    
    # Write to a physical log file in workspace
    with open("print_jobs.log", "a", encoding="utf-8") as f:
        f.write(f"\n--- PRINT JOB AT {timestamp} ---\n")
        f.write(receipt_text)
        f.write("\n")
        
    await manager.broadcast({
        "type": "print_job_created",
        "job": job
    })
    
    return {
        "status": "success",
        "message": f"Receipt for Table {payload.table_number} pushed to simulated thermal printing queue.",
        "job": job
    }

@app.get("/api/print/queue")
def get_print_queue():
    return print_queue
