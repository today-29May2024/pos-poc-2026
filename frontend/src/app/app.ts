import { Component, signal, computed, inject, effect, untracked } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { PosService, Table, MenuItem, OrderItem, Order, PrintJob, ModifierSide } from './pos.service';

@Component({
  selector: 'app-root',
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrl: './app.css'
})
export class App {
  // Inject the reactive POS service
  protected readonly posService = inject(PosService);

  // Tab navigation
  protected readonly activeView = signal<'tables' | 'quickOrder' | 'printHub'>('tables');

  // Selected table state
  protected readonly selectedTableId = signal<number | null>(null);
  protected readonly selectedTable = computed(() => {
    const id = this.selectedTableId();
    return this.posService.tables().find(t => t.id === id) || null;
  });

  // Active order details for the selected table
  protected readonly activeOrder = signal<Order | null>(null);

  // Quick tap screen table target
  protected readonly quickOrderTableId = signal<number>(1);

  // Order Draft state (for placing orders with custom modifiers)
  protected readonly draftItems = signal<OrderItem[]>([]);
  protected selectedMenuItemId = signal<string>('');
  
  // Custom modifiers available in the draft
  protected readonly modifierSides = [
    { name: 'Extra Cheese', extra_price: 1.50 },
    { name: 'Crispy Bacon', extra_price: 2.50 },
    { name: 'Fried Egg', extra_price: 1.80 },
    { name: 'Gluten-Free Bun', extra_price: 2.00 }
  ];
  protected readonly selectedSides = signal<{ [key: string]: boolean }>({});
  
  protected readonly exclusions = ['Onions', 'Pickles', 'Tomatoes', 'Lettuce', 'Mayo'];
  protected readonly selectedExclusions = signal<{ [key: string]: boolean }>({});

  protected customNote = signal<string>('');
  protected draftQuantity = signal<number>(1);

  protected toggleSide(name: string) {
    const current = this.selectedSides();
    this.selectedSides.set({
      ...current,
      [name]: !current[name]
    });
  }

  protected toggleExclusion(name: string) {
    const current = this.selectedExclusions();
    this.selectedExclusions.set({
      ...current,
      [name]: !current[name]
    });
  }

  // Payment configuration
  protected paymentMethod = signal<string>('Cash');

  constructor() {
    // Modern Angular Signal Effect: automatically load active order details
    // when the selected table's current_order_id changes
    effect(() => {
      const table = this.selectedTable();
      if (table) {
        // Run HTTP calls untracked to avoid circular dependency cycles
        untracked(() => {
          this.loadOrderForTable(table);
        });
      } else {
        this.activeOrder.set(null);
      }
    });

    // Also auto-refresh if selected table's state changes via WebSockets
    effect(() => {
      const tables = this.posService.tables();
      const selectedId = this.selectedTableId();
      if (selectedId) {
        const table = tables.find(t => t.id === selectedId);
        if (table) {
          untracked(() => {
            this.loadOrderForTable(table);
          });
        }
      }
    });
  }

  private loadOrderForTable(table: Table) {
    if (table.current_order_id) {
      this.posService.fetchOrder(table.current_order_id).subscribe({
        next: (order) => this.activeOrder.set(order),
        error: () => this.activeOrder.set(null)
      });
    } else {
      this.activeOrder.set(null);
    }
  }

  protected setView(view: 'tables' | 'quickOrder' | 'printHub') {
    this.activeView.set(view);
    // If opening quick tap, default target table to selected table or table 1
    if (view === 'quickOrder') {
      const currentSel = this.selectedTableId();
      if (currentSel) {
        this.quickOrderTableId.set(currentSel);
      }
    }
  }

  protected selectTable(id: number) {
    this.selectedTableId.set(id);
    this.clearDraft();
  }

  // --- Draft Management ---
  protected addMenuItemToDraft() {
    const itemIdStr = this.selectedMenuItemId();
    if (!itemIdStr) return;

    const itemId = parseInt(itemIdStr, 10);
    const menuItems = this.posService.menuItems();
    const item = menuItems.find(m => m.id === itemId);
    if (!item) return;

    if (item.stock_count < this.draftQuantity()) {
      this.posService.addAlert(`Cannot add: only ${item.stock_count} units left of ${item.name}`, 'danger');
      return;
    }

    // Process Sides Modifiers
    const sides: ModifierSide[] = [];
    let sidesCost = 0;
    for (const side of this.modifierSides) {
      if (this.selectedSides()[side.name]) {
        sides.push({ name: side.name, extra_price: side.extra_price });
        sidesCost += side.extra_price;
      }
    }

    // Process Exclusions
    const excl: string[] = [];
    for (const key of this.exclusions) {
      if (this.selectedExclusions()[key]) {
        excl.push(key);
      }
    }

    const itemSubtotal = (item.base_price + sidesCost) * this.draftQuantity();

    const draftItem: OrderItem = {
      menu_item_id: item.id,
      quantity: this.draftQuantity(),
      modifiers: {
        sides,
        exclusions: excl,
        custom_instructions: this.customNote()
      },
      // Display helper fields
      name: item.name,
      base_price: item.base_price,
      subtotal: itemSubtotal
    };

    this.draftItems.update(items => [...items, draftItem]);

    // Reset draft item selection fields
    this.selectedMenuItemId.set('');
    this.selectedSides.set({});
    this.selectedExclusions.set({});
    this.customNote.set('');
    this.draftQuantity.set(1);
  }

  protected removeDraftItem(index: number) {
    this.draftItems.update(items => items.filter((_, i) => i !== index));
  }

  protected getDraftTotal(): number {
    return this.draftItems().reduce((sum, item) => sum + (item.subtotal || 0), 0);
  }

  protected clearDraft() {
    this.draftItems.set([]);
    this.selectedMenuItemId.set('');
    this.selectedSides.set({});
    this.selectedExclusions.set({});
    this.customNote.set('');
    this.draftQuantity.set(1);
  }

  protected submitOrder() {
    const tableId = this.selectedTableId();
    if (!tableId || this.draftItems().length === 0) return;

    this.posService.submitOrder(tableId, this.draftItems()).subscribe({
      next: (order) => {
        this.posService.addAlert(`Order #${order.id} sent successfully for Table ${order.table_id}!`, 'info');
        this.clearDraft();
        // The signal effect will auto-load the order
      },
      error: (err) => {
        const errMsg = err.error?.detail || 'Failed to place order';
        this.posService.addAlert(errMsg, 'danger');
      }
    });
  }

  // --- Actions ---
  protected updateStatus(tableId: number, status: string) {
    this.posService.updateTableStatus(tableId, status).subscribe({
      next: () => {
        if (status === 'Available') {
          this.activeOrder.set(null);
        }
      },
      error: (err) => this.posService.addAlert('Failed to update table status', 'danger')
    });
  }

  protected triggerPrint() {
    const table = this.selectedTable();
    const order = this.activeOrder();
    if (!table || !order) return;

    // Map the DB order items format for print hub payload compatibility
    const itemsPayload = order.items.map(item => ({
      name: item.menu_item?.name || `Item #${item.menu_item_id}`,
      quantity: item.quantity,
      subtotal: item.subtotal,
      modifiers: item.modifiers
    }));

    this.posService.printReceipt(
      table.number,
      order.id,
      itemsPayload,
      order.total_amount,
      this.paymentMethod()
    ).subscribe({
      next: (res) => {
        this.posService.addAlert(`Simulated receipt dispatched to Print Hub!`, 'info');
        // Automatically transition table status to Check Printed
        this.updateStatus(table.id, 'Check Printed');
      },
      error: (err) => this.posService.addAlert('Simulated print failed', 'danger')
    });
  }

  // --- Quick Tap Countdowns ---
  protected handleQuickTap(menuItem: MenuItem) {
    const targetTableId = this.quickOrderTableId();
    if (!targetTableId) {
      this.posService.addAlert('Please select a target table for Quick Tap ordering.', 'warning');
      return;
    }

    if (menuItem.stock_count <= 0) {
      this.posService.addAlert(`'${menuItem.name}' is out of stock (86'ed).`, 'danger');
      return;
    }

    this.posService.quickOrderSingleItem(targetTableId, menuItem.id).subscribe({
      next: (res) => {
        // Locally decrement stock immediately to feel snappy
        this.posService.menuItems.update(items =>
          items.map(item => item.id === menuItem.id ? { ...item, stock_count: res.new_stock } : item)
        );
        this.posService.addAlert(`Registered 1x ${menuItem.name} for Table ${targetTableId}. Stock: ${res.new_stock}`, 'info');
      },
      error: (err) => {
        const errMsg = err.error?.detail || 'Quick Tap ordering failed';
        this.posService.addAlert(errMsg, 'danger');
      }
    });
  }
}
