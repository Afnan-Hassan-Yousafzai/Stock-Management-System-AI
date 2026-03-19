from datetime import datetime
import sqlite3
from werkzeug.security import generate_password_hash
import os


# 🔥 Universal Path Logic: Ye khud pata lagayega ke DB kahan hai
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'database.db')

def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30) # Timeout barha diya
    conn.execute('PRAGMA journal_mode=WAL;') # 🔥 Write-Ahead Logging on (No more locks!)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    
    # 1) Create factory_invoices first (acts as parent table for uploaded invoice batches).
    conn.execute('''CREATE TABLE IF NOT EXISTS factory_invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_number TEXT UNIQUE,
        upload_date TEXT,
        status TEXT DEFAULT 'PENDING'        
    )''')

    # 2) Create company table for customer/vendor identity records.
    conn.execute('''CREATE TABLE IF NOT EXISTS company (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        role TEXT DEFAULT 'Client'
    )''')

    # 3) Create stock table linked to factory_invoices via batch_id.
    conn.execute('''CREATE TABLE IF NOT EXISTS stock (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id INTEGER,
        name TEXT NOT NULL,
        quantity REAL DEFAULT 0,
        price_usd REAL,
        cost_mad REAL,
        current_stock REAL,
        FOREIGN KEY(batch_id) REFERENCES factory_invoices(id)
    )''')

    

    # 4) 🔥 RESTORED & UPDATED: Sales Table (Ab Tax bhi save karega)
    conn.execute('''CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT,
        item_id INTEGER,
        item_name TEXT,
        quantity_sold REAL,
        price_usd REAL,
        cost_mad REAL,
        tva_amount REAL DEFAULT 0,  -- 🔥 Added for Tax Tracking
        sale_date TEXT,
        FOREIGN KEY (item_id) REFERENCES stock (id)
    )''')

  

    # 6) Invoices Table (Cleaned and Updated)
    conn.execute('''CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_number TEXT UNIQUE,
        client_name TEXT,
        total_ht REAL,
        tva_amount REAL DEFAULT 0, 
        total_ttc REAL,
        created_date TEXT,
        status TEXT DEFAULT 'UNPAID',
        bank_operation_id INTEGER,
        part_no INTEGER DEFAULT 1,
        total_parts INTEGER DEFAULT 1,
        internal_id TEXT
    )''')
 # Naya Table: Scanned Checks Portfolio ke liye
    conn.execute('''
            CREATE TABLE IF NOT EXISTS scanned_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_name TEXT NOT NULL,
                amount REAL NOT NULL,
                date TEXT NOT NULL,
                check_number TEXT,
                status TEXT DEFAULT 'PENDING',
                internal_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')


    # 5) Create bank_operations table for reconciliation pipeline.
    conn.execute('''CREATE TABLE IF NOT EXISTS bank_operations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operation_date TEXT,
        amount REAL,
        description TEXT,
        original_description TEXT, -- Naya Column: Asli Bank Text ke liye
        internal_id TEXT,          -- Naya Column: TRX-1457 tracking number ke liye
        type TEXT, -- CHECK, TRANSFER, DEPOSIT, DRAFT
        status TEXT DEFAULT 'UNMATCHED',
        linked_invoice_id INTEGER
    )''')

    # 6) Create invoices table used for billing and payment status tracking.
    conn.execute('''CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT UNIQUE,
    client_name TEXT,
    total_ht REAL,
    tva_amount REAL, 
    total_ttc REAL,
    created_date TEXT,
    status TEXT DEFAULT 'UNPAID',
    bank_operation_id INTEGER,
    part_no INTEGER DEFAULT 1,      -- Split-invoice part index.
    total_parts INTEGER DEFAULT 1   -- Total number of parts in the split invoice group.
)''')

    # 7) Create related_costs table for freight/logistics/customs allocations.
    conn.execute('''CREATE TABLE IF NOT EXISTS related_costs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT,
        cost_type TEXT, 
        amount REAL,
        document_ref TEXT,
        upload_date TEXT
    )''')

    conn.execute('''CREATE TABLE IF NOT EXISTS ai_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_name TEXT,
        clarity_score REAL,
        processing_time REAL,
        status TEXT,
        upload_date TEXT
    )''')
    # Create users table for authentication and role-based access control.
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'user'
        )
    ''')

    conn.execute('''CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)''')
    
    # Create item_aliases table to persist AI-name to master-name mappings.
    conn.execute('''CREATE TABLE IF NOT EXISTS item_aliases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        alias_name TEXT UNIQUE NOT NULL,
        master_item_name TEXT NOT NULL
    )''')
    
    # Bootstrap default admin account if it does not exist.
    admin_check = conn.execute("SELECT * FROM users WHERE username = 'admin'").fetchone()
    
    if not admin_check:
        
        hashed_pw = generate_password_hash('123') 
        conn.execute('''
            INSERT INTO users (username, password, role) 
            VALUES (?, ?, ?)
        ''', ('admin', hashed_pw, 'admin'))
        print("Super Admin account created automatically!")

    conn.commit()
    conn.close()
    print("--- DATABASE: All tables initialized successfully! ---")

def get_all_stock():
    conn = get_db_connection()
    stock = conn.execute('SELECT * FROM stock').fetchall()
    conn.close()
    return stock

def save_stock_batch(results, batch_id=None):
    """Saves calculated articles directly into their specific File/Container"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    for item in results:
        # 🔥 THE FIX: Ab data batch_id ke sath save hoga
        cursor.execute('''
            INSERT INTO stock (batch_id, name, quantity, price_usd, cost_mad, current_stock)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (batch_id, item['name'], item['quantity'], item['price_usd'], item['cost_mad'], item['quantity']))
    
    conn.commit()
    conn.close() 
    print(f"--- DATABASE: Stock batch saved successfully under Batch ID {batch_id}! ---")



def get_sales_by_month(month, year=None):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # Normalize month to zero-padded format (e.g., 3 -> 03) for SQLite strftime filtering.
    formatted_month = str(month).zfill(2)
    
    # Query note: group by fields chosen to preserve unique sale snapshots while still aggregating split lines.
    query = """
        SELECT 
            MIN(id) as id, 
            item_name, 
            SUM(quantity_sold) as quantity_sold, 
            AVG(price_usd) as price_usd, 
            AVG(cost_mad) as cost_mad, 
            MAX(sale_date) as sale_date 
        FROM sales 
        WHERE strftime('%m', sale_date) = ?
    """
    
    params = [formatted_month]
    
    if year:
        query += " AND strftime('%Y', sale_date) = ?"
        params.append(str(year))
    
    # Alternative grouping strategy if transaction_id-based grouping is fully adopted.
    # query += " GROUP BY transaction_id, item_name ORDER BY sale_date DESC"
    
    # Fallback grouping for legacy structure where transaction_id aggregation is not yet used.
    query += " GROUP BY sale_date, item_name ORDER BY sale_date DESC"
    
    sales = conn.execute(query, params).fetchall()
    conn.close()
    return sales

# Canonical sale recorder retained for compatibility with legacy stock-id based flow.
def record_sale(stock_id, qty):
    """V1 Requirement: Record sale with financial data for dashboard"""
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    # Read unit prices from stock row so historical sale values remain accurate at sale time.
    item = conn.execute('SELECT price_usd, cost_mad, name FROM stock WHERE id = ?', (stock_id,)).fetchone()
    
    if item:
        # Persist item_id because sales table is designed to reference stock.id.
        conn.execute('''
            INSERT INTO sales (item_id, item_name, quantity_sold, price_usd, cost_mad, sale_date)
            VALUES (?, ?, ?, ?, ?, datetime('now'))
        ''', (stock_id, item['name'], qty, item['price_usd'], item['cost_mad']))
        conn.commit()
        conn.close()
        return True
    return False

# Delete-stock helper used by flows where dashboard data relies on the quantity column.
def delete_stock_item(item_id):
    conn = get_db_connection()
    conn.execute('DELETE FROM stock WHERE id = ?', (item_id,))
    conn.commit()
    conn.close()

def delete_sale_record(sale_id):
    conn = get_db_connection()
    # Fetch sale details so stock quantity can be restored before sale deletion.
    sale = conn.execute('SELECT item_id, quantity_sold FROM sales WHERE id = ?', (sale_id,)).fetchone()
    if sale:
        # Restore stock quantity.
        conn.execute('UPDATE stock SET current_stock = current_stock + ? WHERE id = ?', 
                     (sale['quantity_sold'], sale['item_id']))
        # Delete the sale record after restoration.
        conn.execute('DELETE FROM sales WHERE id = ?', (sale_id,))
    conn.commit()
    conn.close()
def clear_all_stock():
     conn = get_db_connection()
     conn.execute('DELETE FROM stock')
     conn.execute('DELETE FROM factory_invoices')
     
     # 🔥 THE FIX: Hash (Fingerprint) history ko bhi wipe karein taake dobara same file upload ho sakay
     try:
         conn.execute('DELETE FROM document_hashes')
     except:
         pass # In case table kisi wajah se na bani ho toh error na aaye
         
     conn.commit()
     conn.close()

def clear_all_sales():
    conn = get_db_connection()
    conn.execute('DELETE FROM sales')
    conn.commit()
    conn.close()

def get_stock_by_id(stock_id):
    conn = get_db_connection()
    # Enable dict-style row access (e.g., item['quantity']).
    conn.row_factory = sqlite3.Row 
    item = conn.execute('SELECT * FROM stock WHERE id = ?', (stock_id,)).fetchone()
    conn.close()
    return item


def update_stock_after_sale(stock_id, qty_sold):
    """V1 Requirement: Auto-cleanup zero stock items"""
    try:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Decrease stock quantity by sold amount.
        conn.execute('UPDATE stock SET quantity = quantity - ? WHERE id = ?', (qty_sold, stock_id))
        
        # 2) Check remaining quantity after update.
        item = conn.execute('SELECT quantity FROM stock WHERE id = ?', (stock_id,)).fetchone()
        
        if item and item['quantity'] <= 0:
            # 3) Remove depleted stock rows to keep inventory clean.
            conn.execute('DELETE FROM stock WHERE id = ?', (stock_id,))
            print(f"DEBUG: Item {stock_id} is now zero and has been removed from stock.")
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error updating/deleting stock: {e}")
        return False
    finally:        # 🔥 Ultimate safety net to prevent DB locks in case of unexpected errors.
        if conn:
            conn.close()
    
def get_sales_by_month(month, year=None):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # 1) Normalize month to zero-padded format required by SQLite date filtering.
    formatted_month = str(month).zfill(2)
    
    # 2) Base query groups by item_name and sale_date:
    #    - merges split sales created at the same timestamp,
    #    - keeps different-time transactions separate.
    query = """
        SELECT 
            MAX(id) as id, 
            item_name, 
            SUM(quantity_sold) as quantity_sold, 
            AVG(price_usd) as price_usd, 
            AVG(cost_mad) as cost_mad, 
            sale_date 
        FROM sales 
        WHERE strftime('%m', sale_date) = ?
    """
    
    params = [formatted_month]
    
    if year:
        query += " AND strftime('%Y', sale_date) = ?"
        params.append(str(year))
    
    # 3) Final grouping must include sale_date to preserve temporal transaction boundaries.
    query += " GROUP BY item_name, sale_date ORDER BY sale_date DESC"
    
    sales = conn.execute(query, params).fetchall()
    conn.close()
    return sales
def get_sale_by_id(sale_id):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    # Fetch sale by primary key column id.
    sale = conn.execute('SELECT * FROM sales WHERE id = ?', (sale_id,)).fetchone()
    conn.close()
    return sale

# Consolidate stock by normalized item name and cost, not by name alone.
def get_consolidated_stock():
    conn = get_db_connection()
    
    # 🔥 THE FIX: Ab stock 'Mix' nahi hoga, balkay apni File/Container ke hisaab se alag aayega
    # Jo stock khatam (quantity <= 0) ho chuka hai, wo khud ba khud 'Archive' ho jayega (WHERE s.quantity > 0)
    query = """
        SELECT 
            COALESCE(f.batch_number, 'MANUAL/OLD STOCK') as file_name,
            f.upload_date,
            TRIM(UPPER(s.name)) as name, 
            SUM(s.quantity) as quantity, 
            AVG(s.price_usd) as price_usd, 
            s.cost_mad 
        FROM stock s
        LEFT JOIN factory_invoices f ON s.batch_id = f.id
        WHERE s.quantity > 0
        GROUP BY f.batch_number, TRIM(UPPER(s.name)), s.cost_mad
        ORDER BY f.upload_date ASC
    """
    stock = conn.execute(query).fetchall()
    conn.close()
    return stock

# Quantity lookup that includes cost dimension to avoid cross-cost mixing.
def get_total_qty_by_name_and_cost(name, cost_mad):
    conn = get_db_connection()
    result = conn.execute('SELECT SUM(quantity) FROM stock WHERE TRIM(UPPER(name)) = ? AND cost_mad = ?', (name, cost_mad)).fetchone()
    conn.close()
    return result[0] if result[0] else 0

def record_sale_fifo(name, cost_mad, total_qty_to_sell, t_id, external_conn=None):
    conn = None
    try:
        if external_conn:
            conn = external_conn
        else:
            conn = get_db_connection()
            
        # ====================================================================
        # 🔥 THE STRICT FIFO FIX: 'AND cost_mad = ?' permanently hata diya!
        # Ab yeh sirf NAAM dekhega aur hamesha sabse purani batch (ASC) se uthayega
        # ====================================================================
        batches = conn.execute('''
            SELECT * FROM stock 
            WHERE TRIM(UPPER(name)) = ? AND quantity > 0
            ORDER BY COALESCE(batch_id, 0) ASC, id ASC
        ''', (name.strip().upper(),)).fetchall()
        
        remaining = total_qty_to_sell
        
        for batch in batches:
            if remaining <= 0: break
            take = min(batch['quantity'], remaining)
            
            # Sale record karna (yeh historical exact container cost use karega)
            conn.execute('''INSERT INTO sales (transaction_id, item_id, item_name, quantity_sold, cost_mad, price_usd, sale_date) 
                            VALUES (?, ?, ?, ?, ?, ?, datetime('now'))''', 
                         (t_id, batch['id'], batch['name'], take, batch['cost_mad'], batch['price_usd']))
            
            # Database se real container ka stock minus karna
            conn.execute('UPDATE stock SET quantity = quantity - ? WHERE id = ?', (take, batch['id']))
            remaining -= take
            
        # Jo items bilkul 0 ho gaye unko saaf kar dena
        conn.execute('DELETE FROM stock WHERE quantity <= 0')
        
        if not external_conn:
            conn.commit()
            
        return True
    except Exception as e:
        print(f"Error in record_sale_fifo: {e}")
        return False
    finally:
        if not external_conn and conn:
            conn.close()
def get_recent_sales():
    """Return latest 10 dashboard sales using grouped rows for split-sale readability."""
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # GROUP BY is used to merge FIFO split lines created at the same sale timestamp.
    query = """
        SELECT 
            MIN(id) as id, 
            item_name, 
            SUM(quantity_sold) as quantity_sold, 
            AVG(cost_mad) as cost_mad, 
            MAX(sale_date) as sale_date 
        FROM sales 
        GROUP BY sale_date, item_name
        ORDER BY sale_date DESC 
        LIMIT 10
    """
    sales = conn.execute(query).fetchall()
    conn.close()
    return sales

# Fetch unmatched bank operations for reconciliation sidebar.
def get_unmatched_bank_ops():
    conn = get_db_connection()
    # Include only entries not yet linked/matched to an invoice.
    ops = conn.execute('SELECT * FROM bank_operations WHERE status = "UNMATCHED" ORDER BY operation_date DESC').fetchall()
    conn.close()
    return ops

# Smart invoice suggestion search using amount tolerance.
def find_invoice_suggestions(search_amount):
    conn = get_db_connection()
    # Required tolerance window: ±5 DH.
    tolerance = 5
    min_amt = search_amount - tolerance
    max_amt = search_amount + tolerance
    
    # Query unpaid invoices in tolerance window.
    # Note: a company join can be added later if invoice-to-company foreign key is introduced.
    # Current implementation reads client_name directly from invoices.
    query = "SELECT * FROM invoices WHERE status = 'UNPAID' AND total_ttc BETWEEN ? AND ?"
    suggestions = conn.execute(query, (min_amt, max_amt)).fetchall()
    conn.close()
    return suggestions

# Reconciliation confirmer: mark invoice paid and mark one matching bank operation as matched.
def confirm_reconciliation(invoice_id, amount_received):
    conn = get_db_connection()
    try:
        # A) Set selected invoice status to PAID.
        conn.execute('UPDATE invoices SET status = "PAID" WHERE id = ?', (invoice_id,))
        
        # B) Mark one unmatched bank operation as MATCHED when amount is within tolerance.
        conn.execute('''
            UPDATE bank_operations 
            SET status = "MATCHED", linked_invoice_id = ? 
            WHERE amount BETWEEN ? AND ? AND status = "UNMATCHED"
            LIMIT 1
        ''', (invoice_id, amount_received - 5, amount_received + 5))
        
        conn.commit()
        return True
    except Exception as e:
        print(f"Reconciliation Error: {e}")
        return False
    finally:
        conn.close()

def get_master_name(raw_name):
    """Resolve AI-extracted raw item name to canonical stock/master item naming."""
    conn = None
    try:
        conn = get_db_connection()
        raw_name = raw_name.strip().upper()
        
        # 1) Try exact direct match against stock names.
        res = conn.execute("SELECT name FROM stock WHERE UPPER(name) = ? LIMIT 1", (raw_name,)).fetchone()
        if res:
            return res['name'], "EXACT"

        # 2) If no direct match, check alias memory table.
        res = conn.execute("SELECT master_item_name FROM item_aliases WHERE UPPER(alias_name) = ?", (raw_name,)).fetchone()
        if res:
            return res['master_item_name'], "ALIAS"

        return raw_name, "NEW"  
    finally:
        if conn:
            conn.close()
def save_new_alias(alias, master):
    """Persist user-confirmed alias mapping for future AI normalization reuse."""
    conn = get_db_connection()
    try:
        conn.execute("INSERT OR REPLACE INTO item_aliases (alias_name, master_item_name) VALUES (?, ?)", 
                     (alias.strip().upper(), master.strip().upper()))
        conn.commit()
    except Exception as e:
        print(f"Error saving alias: {e}")
    finally:
        conn.close()

def get_all_product_names():
    """Return all distinct product names for dropdown/autocomplete controls."""
    conn = get_db_connection()
    names = conn.execute("SELECT DISTINCT name FROM stock").fetchall()
    conn.close()
    return [n['name'] for n in names]

def log_ai_activity(file_name, clarity_score, processing_time, status):
    """Store AI processing audit event in ai_logs table."""
    try:
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO ai_logs (file_name, clarity_score, processing_time, status, upload_date)
            VALUES (?, ?, ?, ?, ?)
        ''', (file_name, clarity_score, processing_time, status, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
        print(f"📊 LOGGED: {file_name} activity saved to ai_logs.")
    except Exception as e:
        print(f"❌ LOGGING ERROR: {e}")

def create_new_batch(file_name):
    """Naya Container/File register karega aur uski ID return karega"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 🔥 THE FIX: UNIQUE CONSTRAINT BYPASS (Naam ke aagay Exact Time laga dein)
    from datetime import datetime
    unique_name = f"{file_name} - {datetime.now().strftime('%H:%M:%S')}"
    
    # Nayi file ka record banayen
    cursor.execute('''
        INSERT INTO factory_invoices (batch_number, upload_date, status) 
        VALUES (?, datetime('now'), 'UPLOADED')
    ''', (unique_name,))
    
    batch_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return batch_id