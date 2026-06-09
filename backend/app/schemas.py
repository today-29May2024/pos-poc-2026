from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime

class MenuItemBase(BaseModel):
    name: str
    base_price: float
    stock_count: int
    description: Optional[str] = None
    category: str

class MenuItemCreate(MenuItemBase):
    pass

class MenuItemResponse(MenuItemBase):
    id: int

    class Config:
        from_attributes = True

class TableBase(BaseModel):
    number: int
    status: str
    current_order_id: Optional[int] = None

class TableResponse(TableBase):
    id: int

    class Config:
        from_attributes = True

class ModifierSide(BaseModel):
    id: Optional[int] = None
    name: str
    extra_price: float = 0.0

class OrderItemModifier(BaseModel):
    sides: Optional[List[ModifierSide]] = []
    exclusions: Optional[List[str]] = []
    custom_instructions: Optional[str] = ""

class OrderItemCreate(BaseModel):
    menu_item_id: int
    quantity: int = 1
    modifiers: Optional[OrderItemModifier] = None

class OrderItemResponse(BaseModel):
    id: int
    order_id: int
    menu_item_id: int
    quantity: int
    modifiers: Optional[Dict[str, Any]] = None
    subtotal: float

    class Config:
        from_attributes = True

class OrderCreate(BaseModel):
    table_id: int
    items: List[OrderItemCreate]

class OrderResponse(BaseModel):
    id: int
    table_id: int
    status: str
    total_amount: float
    created_at: datetime
    items: List[OrderItemResponse]

    class Config:
        from_attributes = True

class PrintReceiptPayload(BaseModel):
    table_number: int
    order_id: int
    items: List[Dict[str, Any]]
    total_amount: float
    payment_method: str = "Cash"
