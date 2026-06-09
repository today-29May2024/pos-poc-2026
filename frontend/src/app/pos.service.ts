import { Injectable, signal, computed, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface MenuItem {
  id: number;
  name: string;
  base_price: number;
  stock_count: number;
  description?: string;
  category: string;
}

export interface Table {
  id: number;
  number: number;
  status: 'Available' | 'Ordered' | 'Check Printed' | 'Dirty';
  current_order_id?: number | null;
}

export interface ModifierSide {
  id?: number;
  name: string;
  extra_price: number;
}

export interface OrderItemModifier {
  sides: ModifierSide[];
  exclusions: string[];
  custom_instructions: string;
}

export interface OrderItem {
  menu_item_id: number;
  quantity: number;
  modifiers?: OrderItemModifier;
  // Read-only frontend view properties
  name?: string;
  base_price?: number;
  subtotal?: number;
}

export interface Order {
  id: number;
  table_id: number;
  status: string;
  total_amount: number;
  created_at: string;
  items: any[];
}

export interface PrintJob {
  timestamp: string;
  table_number: number;
  order_id: number;
  total_amount: number;
  payment_method: string;
  receipt_text: string;
}

@Injectable({
  providedIn: 'root'
})
export class PosService {
  private http = inject(HttpClient);
  
  // API URLs (Assumed backend runs on port 8000)
  private apiBaseUrl = 'http://localhost:8000/api';
  private wsUrl = 'ws://localhost:8000/ws/table-updates';
  private socket?: WebSocket;

  // App Signals
  public tables = signal<Table[]>([]);
  public menuItems = signal<MenuItem[]>([]);
  public printQueue = signal<PrintJob[]>([]);
  public wsConnected = signal<boolean>(false);
  public alerts = signal<{ message: string; timestamp: Date; type: 'info' | 'warning' | 'danger' }[]>([]);

  // Computed signals
  public eightySixedItems = computed(() => 
    this.menuItems().filter(item => item.stock_count <= 0)
  );

  constructor() {
    this.loadInitialData();
    this.connectWebSocket();
  }

  private loadInitialData() {
    // Fetch tables
    this.http.get<Table[]>(`${this.apiBaseUrl}/tables`).subscribe({
      next: (data) => this.tables.set(data),
      error: (err) => this.addAlert('Failed to load tables. Is the backend running?', 'danger')
    });

    // Fetch menu items
    this.http.get<MenuItem[]>(`${this.apiBaseUrl}/menu`).subscribe({
      next: (data) => this.menuItems.set(data),
      error: (err) => this.addAlert('Failed to load menu items.', 'danger')
    });

    // Fetch print queue
    this.http.get<PrintJob[]>(`${this.apiBaseUrl}/print/queue`).subscribe({
      next: (data) => this.printQueue.set(data),
      error: (err) => console.error('Failed to load print queue', err)
    });
  }

  public connectWebSocket() {
    if (this.socket) {
      this.socket.close();
    }

    try {
      this.socket = new WebSocket(this.wsUrl);

      this.socket.onopen = () => {
        this.wsConnected.set(true);
        this.addAlert('Connected to POS Real-Time Service', 'info');
      };

      this.socket.onclose = () => {
        this.wsConnected.set(false);
        this.addAlert('Disconnected from POS Real-Time Service. Reconnecting in 5s...', 'warning');
        setTimeout(() => this.connectWebSocket(), 5000);
      };

      this.socket.onerror = (error) => {
        console.error('WebSocket Error:', error);
        this.wsConnected.set(false);
      };

      this.socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data);
          this.handleWebSocketMessage(message);
        } catch (e) {
          console.error('Error parsing WS message', e);
        }
      };
    } catch (e) {
      console.error('Failed to create WebSocket client', e);
      setTimeout(() => this.connectWebSocket(), 5000);
    }
  }

  private handleWebSocketMessage(msg: any) {
    switch (msg.type) {
      case 'connection_established':
        console.log('WS Connection established on backend:', msg.time);
        break;

      case 'table_update':
        const updatedTable = msg.table as Table;
        this.tables.update(currentTables => 
          currentTables.map(t => t.id === updatedTable.id ? { ...t, ...updatedTable } : t)
        );
        this.addAlert(`Table ${updatedTable.number} status updated to ${updatedTable.status}`, 'info');
        break;

      case 'item_86':
        const itemId = msg.item_id;
        const itemName = msg.name;
        // Set stock count to 0 in our local state
        this.menuItems.update(currentItems =>
          currentItems.map(item => item.id === itemId ? { ...item, stock_count: 0 } : item)
        );
        this.addAlert(`⚠️ ITEM 86 ALERT: '${itemName}' is now out of stock!`, 'danger');
        break;

      case 'print_job_created':
        this.printQueue.update(queue => [msg.job, ...queue]);
        this.addAlert(`Simulated receipt printed for Table ${msg.job.table_number}`, 'info');
        break;

      default:
        console.log('Unknown WebSocket message received:', msg);
    }
  }

  public updateTableStatus(tableId: number, status: string): Observable<Table> {
    return this.http.post<Table>(`${this.apiBaseUrl}/tables/${tableId}/status`, { status });
  }

  public submitOrder(tableId: number, items: OrderItem[]): Observable<Order> {
    return this.http.post<Order>(`${this.apiBaseUrl}/orders`, {
      table_id: tableId,
      items: items
    });
  }

  public quickOrderSingleItem(tableId: number, menuItemId: number): Observable<any> {
    return this.http.post<any>(`${this.apiBaseUrl}/order/item`, {
      table_id: tableId,
      menu_item_id: menuItemId
    });
  }

  public printReceipt(tableNumber: number, orderId: number, items: any[], totalAmount: number, paymentMethod: string = 'Cash'): Observable<any> {
    return this.http.post<any>(`${this.apiBaseUrl}/print`, {
      table_number: tableNumber,
      order_id: orderId,
      items: items,
      total_amount: totalAmount,
      payment_method: paymentMethod
    });
  }

  public fetchOrder(orderId: number): Observable<Order> {
    return this.http.get<Order>(`${this.apiBaseUrl}/orders/${orderId}`);
  }

  public addAlert(message: string, type: 'info' | 'warning' | 'danger' = 'info') {
    const currentAlerts = this.alerts();
    // Keep max 5 alerts
    const updatedAlerts = [{ message, timestamp: new Date(), type }, ...currentAlerts.slice(0, 4)];
    this.alerts.set(updatedAlerts);
  }

  public clearAlerts() {
    this.alerts.set([]);
  }
}
