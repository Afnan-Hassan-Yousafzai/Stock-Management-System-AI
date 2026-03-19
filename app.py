from flask import Flask, flash, jsonify, render_template, request, redirect, url_for, session # Session is imported here because it is used across authentication and cost-capture workflows.
import os
from logic import calculate_confidence
import database
from datetime import datetime
import ai_engine
import sqlite3
import json
import time 
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import timedelta
from flask import session
import hashlib

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.secret_key = 'fois5_secret_key_2026' 
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=30)
# 1. First make way
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Refresh and extend the session lifetime on every request so active users are not logged out unexpectedly.
@app.before_request
def make_session_permanent():
    """Mark the session as permanent and reset the lifetime on every request to prevent early logout."""
    session.permanent = True
    app.permanent_session_lifetime = timedelta(minutes=30)
    

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login' # Redirect unauthenticated users to the login route when they try to access protected pages.

# User model used by Flask-Login. The role field is required for authorization checks in admin-only actions.
class User(UserMixin):
    def __init__(self, id, username, role): # Role is required so templates/routes can apply permission-based behavior.
        self.id = id
        self.username = username
        self.role = role

@login_manager.user_loader
def load_user(user_id):
    """Reload the User object from the database by ID for each authenticated request."""
    conn = database.get_db_connection()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    conn.close()
    if user:
        # Pass role explicitly into the User object to keep role-based guards functional.
        return User(user['id'], user['username'], user['role']) 
    return None

    

database.init_db()
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)



@app.route('/login', methods=['GET', 'POST'])
def login():
    """Handle GET (render login form) and POST (validate credentials) for user authentication."""
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = database.get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        conn.close()
        
        if user and check_password_hash(user['password'], password):
            # Include role in session user object so post-login permission checks work correctly.
            user_obj = User(user['id'], user['username'], user['role']) 
            login_user(user_obj)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password!', 'danger')
            
    return render_template('login.html')
# Logout route: ends the authenticated session and returns the user to the login screen.
@app.route('/logout')
def logout():
    """End the current authenticated session and redirect the user to the login page."""
    logout_user()
    flash("Logged out successfully!", "info")
    return redirect(url_for('login'))

# User management page: available to logged-in users, typically used by admins.
@app.route('/manage_users')
@login_required
def manage_users():
    """Display the user management page with a list of all registered accounts and their roles."""
    conn = database.get_db_connection()
    # Fetch role along with id and username so UI can display user privileges.
    users = conn.execute('SELECT id, username, role FROM users').fetchall() 
    conn.close()
    return render_template('manage_users.html', users=users)

# Add user route: creates a new account with a securely hashed password.
@app.route('/add_user', methods=['POST'])
@login_required
def add_user():
    """Create a new user account with a securely hashed password from the management form."""
    username = request.form['username']
    password = request.form['password']
    hashed_password = generate_password_hash(password)
    
    try:
        conn = database.get_db_connection()
        conn.execute('INSERT INTO users (username, password) VALUES (?, ?)', (username, hashed_password))
        conn.commit()
        conn.close()
        flash(f"User {username} created successfully!", "success")
    except:
        flash("Username already exists!", "danger")
    return redirect(url_for('manage_users'))
# Change password route: updates password for the currently authenticated user only.
@app.route('/change_password', methods=['POST'])
@login_required
def change_password():
    """Update the password for the currently authenticated user."""
    new_password = request.form.get('new_password')
    
    if new_password:
        hashed_pw = generate_password_hash(new_password)
        
        conn = database.get_db_connection()
        # Update only the current user's password to prevent accidental cross-user changes.
        conn.execute("UPDATE users SET password = ? WHERE id = ?", (hashed_pw, current_user.id))
        conn.commit()
        conn.close()
        
        flash("Your password has been updated successfully! Security tightened. 🔒", "success")
    else:
        flash("Password cannot be empty!", "danger")
        
    return redirect(url_for('dashboard'))
# Delete user route: includes admin authorization and self-delete protection.
@app.route('/delete_user/<int:user_id>')
@login_required
def delete_user(user_id):
    """Delete a user account. Restricted to admin role; blocks deletion of the caller's own account."""
    # 1) Security check: only admins are allowed to delete user accounts.
    if current_user.role != 'admin':
        flash("Unauthorized! Only Administrators can delete accounts.", "danger")
        return redirect(url_for('manage_users'))
        
    # 2) Safety check: block users from deleting their own admin account.
    if current_user.id == user_id:
        flash("Action Blocked: You cannot delete your own admin account!", "danger")
        return redirect(url_for('manage_users'))

    # 3) Perform account deletion after all checks pass.
    conn = database.get_db_connection()
    conn.execute('DELETE FROM users WHERE id = ?', (user_id,))
    conn.commit()
    conn.close()
    
    flash("User account deleted successfully.", "success")
    return redirect(url_for('manage_users'))


@app.route('/')
@login_required
def dashboard():
    """Render the main dashboard with sales history, stock summary, AI audit log, and excess-payment cards."""
    now = datetime.now()
    current_year = now.year
    current_month = now.month 
    
    selected_month = request.args.get('month')
    selected_year = request.args.get('year') or str(current_year)
    
    years_list = list(range(2026, current_year + 1)) 
    months_list = [
        ('01', 'January'), ('02', 'February'), ('03', 'March'), ('04', 'April'),
        ('05', 'May'), ('06', 'June'), ('07', 'July'), ('08', 'August'),
        ('09', 'September'), ('10', 'October'), ('11', 'November'), ('12', 'December')
    ]

    conn = database.get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # 🔥 THE FIX: Get latest Exchange Rate from Database
    try:
        rate_row = conn.execute("SELECT value FROM settings WHERE key = 'exchange_rate'").fetchone()
        current_exchange_rate = float(rate_row['value']) if rate_row else 10.50
    except:
        current_exchange_rate = 10.50 # Fallback agar table mein masla ho

    ai_history = conn.execute("SELECT * FROM ai_logs ORDER BY upload_date DESC LIMIT 5").fetchall()
    # Include grand_total per invoice group so split invoices can display complete sale totals.
    base_query = """
        SELECT i.id as inv_id, i.invoice_number, i.client_name, i.total_ttc, i.status, 
            i.part_no, i.total_parts, i.created_date as sale_date,
            ROUND(i.total_ttc - (i.total_ttc / 1.2), 2) as tva_amount,
            GROUP_CONCAT(s.item_name, ' + ') as item_name,
            SUM(s.quantity_sold) as quantity_sold,
            (SELECT SUM(total_ttc) FROM invoices i2 
                WHERE i2.created_date = i.created_date AND i2.client_name = i.client_name) as grand_total
        FROM invoices i
        LEFT JOIN sales s ON i.invoice_number = s.transaction_id
        GROUP BY i.id
    """
    
    if selected_month and selected_year:
        # Use HAVING because the query groups rows and uses aggregate columns.
        query = base_query + " HAVING strftime('%m', i.created_date) = ? AND strftime('%Y', i.created_date) = ? ORDER BY i.created_date DESC"
        recent_sales = conn.execute(query, (selected_month, selected_year)).fetchall()
    else:
        query = base_query + " ORDER BY i.created_date DESC "
        recent_sales = conn.execute(query).fetchall()

    # Compute total revenue from the current filtered result set.
    total_revenue = sum(sale['total_ttc'] for sale in recent_sales) if recent_sales else 0

    # Part 2: Read and parse excess-payment entries from matched bank operations.
    raw_excess = conn.execute("""
        SELECT id, operation_date, description, amount 
        FROM bank_operations 
        WHERE status = 'MATCHED' AND description LIKE '%EXCESS%' 
        ORDER BY operation_date DESC
    """).fetchall()

    processed_excess = []
    for op in raw_excess:
        current_client = "Unknown Client"
        current_ref = "System Entry"
        current_extra = "0.00"
        
        d_text = op['description'] if op['description'] else ""
        if d_text:
            parts = [p.strip() for p in d_text.split('|')]
            for p in parts:
                if "Client:" in p: current_client = p.replace("Client:", "").strip()
                elif "Ref:" in p: current_ref = p.replace("Ref:", "").strip()
                elif "Extra:" in p: current_extra = p.replace("Extra:", "").strip()

        processed_excess.append({
            'op_id': op['id'], 'date': op['operation_date'], 
            'client': current_client, 'ref': current_ref, 'extra_amt': current_extra
        })

    # Part 3: Build inventory aggregates shown in dashboard summary cards.
    stock_items = database.get_consolidated_stock() 
    total_qty = sum(item['quantity'] for item in stock_items) if stock_items else 0
    total_value = sum(item['quantity'] * item['cost_mad'] for item in stock_items) if stock_items else 0
    scanned_checks = conn.execute("SELECT * FROM scanned_checks ORDER BY status DESC, date DESC").fetchall()
    
    conn.close()

    return render_template('dashboard.html', 
                           ai_history=ai_history,
                           scanned_checks=scanned_checks,
                           excess_payments=processed_excess,
                           stock_items=stock_items, 
                           recent_sales=recent_sales,
                           total_qty=round(total_qty, 2),
                           total_value=round(total_value, 2),
                           sales_count=len(recent_sales),
                           months=months_list,
                           years=years_list,
                           selected_month=selected_month,
                           selected_year=selected_year,
                           current_year=current_year,
                           current_month=current_month,
                           total_revenue=total_revenue,
                           exchange_rate=current_exchange_rate) # 🔥 NAYA VARIABLE TEMPLATE KO BHEJ DIYA


@app.route('/view_combined_invoice/<path:invoice_no>')
@login_required
def view_combined_invoice(invoice_no):
    """Merge all split-part invoices into a single consolidated view (Both Bank & Manual Sales)."""
    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Pehle is invoice ki basic details nikalain
        current_inv = conn.execute("""
            SELECT bank_operation_id, total_parts, client_name, created_date 
            FROM invoices WHERE invoice_number = ?
        """, (invoice_no,)).fetchone()
        
        if not current_inv:
            conn.close()
            return f"Error: Invoice {invoice_no} not found.", 404

        bank_op_id = current_inv['bank_operation_id']

        # ======================================================================
        # 🔥 THE FIX: Handle Both "Bank Matched" AND "Manual Sales"
        # ======================================================================
        if bank_op_id and str(bank_op_id).strip() != '' and str(bank_op_id) != 'None':
            # 🔵 SCENARIO A: Bank Matched Sale (Bank ID se saare parts uthao)
            query = """
                SELECT s.item_name, s.quantity_sold, s.cost_mad 
                FROM sales s
                JOIN invoices i ON s.transaction_id = i.invoice_number
                WHERE i.bank_operation_id = ? AND i.created_date = ? AND i.client_name = ?
            """
            valid_items_raw = conn.execute(query, (bank_op_id, current_inv['created_date'], current_inv['client_name'])).fetchall()
        else:
            # 🟢 SCENARIO B: Manual Sale (Date/Time aur Name se saare parts uthao)
            query = """
                SELECT s.item_name, s.quantity_sold, s.cost_mad 
                FROM sales s
                JOIN invoices i ON s.transaction_id = i.invoice_number
                WHERE i.created_date = ? AND i.client_name = ?
            """
            valid_items_raw = conn.execute(query, (current_inv['created_date'], current_inv['client_name'])).fetchall()
        # ======================================================================

        # Safety Check
        if not valid_items_raw:
            conn.close()
            return "Error: No valid parts found for this transaction link.", 404

        # 4) Items ko Group karein (Naam + Price matching)
        item_map = {}
        total_ht_calculated = 0.0
        
        for row in valid_items_raw:
            name = row['item_name']
            qty = row['quantity_sold']
            price_ttc = row['cost_mad']
            price_ht = price_ttc / 1.20
            
            # Unique key to group same items with same price
            key = f"{name}_{price_ttc:.2f}"
            
            if key in item_map:
                item_map[key]['qty'] += qty
                item_map[key]['total_ht'] += (qty * price_ht)
            else:
                item_map[key] = {
                    'name': name,
                    'qty': qty,
                    'price_ht': price_ht,
                    'total_ht': (qty * price_ht)
                }
            
            # Total HT calculation based on valid items
            total_ht_calculated += (qty * price_ht)

        # Template ke liye list taiyar karein
        formatted_items = []
        for data in item_map.values():
            formatted_items.append({
                'item_name': data['name'],
                'quantity_sold': data['qty'],
                'cost_mad': data['price_ht'], 
                'total_mad': data['total_ht']
            })

        # Final Financials (HT aur TVA recalculate karein based on combined TTC)
        total_ttc_combined = total_ht_calculated * 1.20
        tva_combined = total_ttc_combined - total_ht_calculated

        batch = {
            'ref_number': f"COMBINED-{invoice_no}",
            'client_name': current_inv['client_name'],
            'items': formatted_items,
            'total_ht': round(total_ht_calculated, 2),
            'tva': round(tva_combined, 2),
            'total_ttc': round(total_ttc_combined, 2),
            'date': current_inv['created_date'],
            'is_report': True 
        }

        conn.close()
        return render_template('invoice_professional.html', batch=batch)

    except Exception as e:
        print(f"COMBINE ERROR: {e}")
        return f"Error combining invoices: {e}", 500
    
@app.route('/delete_invoice/<path:inv_no>', methods=['POST'])
@login_required
def delete_invoice(inv_no):
    try:
        conn = database.get_db_connection()
        # 1. Pehle sales record delete karein (Stock management ke liye zaroori hai)
        conn.execute("DELETE FROM sales WHERE transaction_id = ?", (inv_no,))
        # 2. Phir main invoice delete karein
        conn.execute("DELETE FROM invoices WHERE invoice_number = ?", (inv_no,))
        conn.commit()
        conn.close()
        flash(f"Invoice {inv_no} deleted successfully.", "success")
    except Exception as e:
        flash(f"Error deleting invoice: {e}", "danger")
    
    return redirect(request.referrer or url_for('history'))
@app.route('/verify_bank_op', methods=['GET', 'POST'])
@login_required
def verify_bank_op():
    if request.method == 'POST':
        file = request.files.get('file')
        if not file: return redirect(url_for('upload_page'))

        filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
        file.save(filepath)

        # Extraction start
        transactions = ai_engine.extract_bank_operations(filepath)

        # 🔥 SAFETY CHECK: AI Busy / Overloaded
        if transactions is None:
            flash("AI Engine is currently busy. Please wait 30 seconds and try again.", "warning")
            return redirect(url_for('upload_page'))

        # 🔥 SAFETY CHECK: No data found
        if not transactions:
            flash("No income transactions found in this document. Please check the PDF.", "info")
            return redirect(url_for('upload_page'))

        # Bulk saving to database
        try:
            conn = database.get_db_connection()
            
            # 🔥 GET TRACKING NUMBER: Client ki requirement (Start at 1457)
            trx_row = conn.execute("SELECT value FROM settings WHERE key = 'last_trx_id'").fetchone()
            current_trx_id = int(trx_row['value']) if trx_row else 1456 # Pehli dafa chalne par 1456 se shuru hoga

            for op in transactions:
                # Number ko +1 karo har entry ke liye
                current_trx_id += 1
                internal_id = f"TRX-{current_trx_id}"
                
                # Ensure description is cleaned and capitalized
                clean_desc = str(op.get('description', 'UNKNOWN')).upper()
                original_desc = str(op.get('original_description', clean_desc)) # Original text
                
                conn.execute('''
                    INSERT INTO bank_operations (operation_date, amount, description, original_description, internal_id, type, status) 
                    VALUES (?, ?, ?, ?, ?, ?, 'UNMATCHED')
                ''', (op['date'], op['amount'], clean_desc, original_desc, internal_id, op['type']))
            
            # Aakhri Tracking Number database mein save kar lo taake agli statement par yahin se aagay barhay
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_trx_id', ?)", (str(current_trx_id),))
            
            conn.commit()
            conn.close()

            flash(f"Successfully imported {len(transactions)} operations into Smart Match.", "success")
            return redirect(url_for('reconciliation'))
            
        except Exception as e:
            flash(f"Database Error: {e}", "danger")
            return redirect(url_for('upload_page'))

    return redirect(url_for('upload_page'))
@app.route('/process_bank_statement', methods=['POST'])
@login_required
def process_bank_statement():
    conn = None 
    try:
        amt = float(request.form.get('amount', 0))
        date = request.form.get('date') or datetime.now().strftime("%Y-%m-%d")
        desc = request.form.get('description', 'BANK ENTRY').strip().upper() or 'BANK ENTRY'
        check_id = request.form.get('check_id') 

        # ==========================================
        # STEP 1: FIND MATCHING BANK OP & SCANNED CHECK
        # ==========================================
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        bank_op = conn.execute(
            "SELECT * FROM bank_operations WHERE amount = ? AND description = ? AND status = 'UNMATCHED' LIMIT 1", 
            (amt, desc)
        ).fetchone()
        
        bank_op_id = bank_op['id'] if bank_op else None
        internal_id = bank_op['internal_id'] if bank_op else "TRX-NEW"

        matched_check_info = None
        if check_id:
            chk = conn.execute("SELECT * FROM scanned_checks WHERE id = ?", (check_id,)).fetchone()
            if chk: matched_check_info = dict(chk)
        else:
            check_query = "SELECT * FROM scanned_checks WHERE status = 'PENDING' AND amount = ?"
            matching_checks = conn.execute(check_query, (amt,)).fetchall()
            if len(matching_checks) == 1:
                matched_check_info = dict(matching_checks[0])
            elif len(matching_checks) > 1:
                for c in matching_checks:
                    if c['client_name'].upper() in desc or desc in c['client_name'].upper():
                        matched_check_info = dict(c)
                        break
        
        # ==========================================
        # STEP 2: THE "BULLDOZER" STOCK LIQUIDATION
        # ==========================================
        stock_rows = conn.execute("""
            SELECT id as stock_id, TRIM(UPPER(name)) as name, quantity, price_usd, cost_mad, batch_id
            FROM stock WHERE quantity > 0.001
            ORDER BY COALESCE(batch_id, 0) ASC, id ASC
        """).fetchall()
        
        available_stock = [dict(row) for row in stock_rows]
        total_real_stock_value = sum(float(s['quantity'] or 0) * float(s['cost_mad'] or 0) for s in available_stock)
        
        if amt > total_real_stock_value:
            if abs(amt - total_real_stock_value) < 10.0:
                amt = total_real_stock_value
            else:
                flash(f"🚨 BLOCKED: Godown has insufficient stock! You need {amt} DH but only have {round(total_real_stock_value, 2)} DH.", "danger")
                return redirect(url_for('reconciliation'))

        picked_all = []
        remaining_to_fulfill = amt

        for s in available_stock:
            if remaining_to_fulfill <= 0.01: break
            item_val = float(s['cost_mad'] or 0.0)
            if item_val <= 0: continue
            
            max_value = float(s['quantity'] or 0.0) * item_val
            take_qty = float(s['quantity'] or 0.0) if max_value <= remaining_to_fulfill else remaining_to_fulfill / item_val
            
            picked_all.append({
                'stock_id': s['stock_id'], 
                'name': s['name'] or 'UNKNOWN ITEM', 
                'qty': take_qty, 
                'price_ttc': item_val, 
                'price_usd': float(s['price_usd'] or 0.0)
            })
            remaining_to_fulfill -= (take_qty * item_val)
            
        if remaining_to_fulfill > 0.5:
            flash(f"🚨 BLOCKED: Stock ran out midway. Short by {round(remaining_to_fulfill, 2)} DH.", "danger")
            return redirect(url_for('reconciliation'))

        # ==========================================
        # STEP 3: PERFECT SPLITTING & HTML "ALIAS BOMB"
        # ==========================================
        op_splits = []
        current_chunk_items = []
        current_chunk_total = 0.0
        CHUNK_LIMIT = 19500.0

        def append_split(chunk_total, items):
            # 🔥 Send EVERY possible total name the HTML might ask for
            op_splits.append({
                'amount': float(chunk_total), 
                'final_ttc': float(chunk_total),
                'total_ttc': float(chunk_total),
                'total': float(chunk_total),
                'total_mad': float(chunk_total),
                'total_ht': float(chunk_total / 1.20),
                'tva': float(chunk_total - (chunk_total / 1.20)),
                'items': items
            })

        def create_item(p, qty_val, total_val):
            # 🔥 Send EVERY possible item field the HTML might ask for
            return {
                'stock_id': p['stock_id'], 
                'name': p['name'], 
                'item_name': p['name'],
                'description': p['name'],
                'qty': float(qty_val), 
                'quantity': float(qty_val),
                'quantity_sold': float(qty_val),
                'price_ttc': float(p['price_ttc']), 
                'price': float(p['price_ttc']),
                'cost_mad': float(p['price_ttc']),  
                'price_mad': float(p['price_ttc']),
                'price_ht': float(p['price_ttc'] / 1.20),
                'total': float(total_val),
                'total_ttc': float(total_val),
                'total_mad': float(total_val),
                'total_ht': float(total_val / 1.20),
                'tva': float(total_val - (total_val / 1.20)),
                'price_usd': float(p['price_usd'])
            }

        for p in picked_all:
            item_qty_left = p['qty']
            while item_qty_left > 0.0001:
                space_in_chunk = CHUNK_LIMIT - current_chunk_total
                if space_in_chunk <= 0.01:
                    append_split(current_chunk_total, current_chunk_items)
                    current_chunk_items = []
                    current_chunk_total = 0.0
                    space_in_chunk = CHUNK_LIMIT
                
                value_of_left = item_qty_left * p['price_ttc']
                if value_of_left <= space_in_chunk:
                    current_chunk_items.append(create_item(p, item_qty_left, value_of_left))
                    current_chunk_total += value_of_left
                    item_qty_left = 0
                else:
                    qty_to_fit = space_in_chunk / p['price_ttc']
                    val_to_fit = qty_to_fit * p['price_ttc']
                    current_chunk_items.append(create_item(p, qty_to_fit, val_to_fit))
                    current_chunk_total += space_in_chunk
                    item_qty_left -= qty_to_fit
        
        if current_chunk_items:
            append_split(current_chunk_total, current_chunk_items)

        operation_details = {
            'original_op': {
                'amount': float(amt), 'date': date, 'description': desc,
                'bank_op_id': bank_op_id, 'internal_id': internal_id 
            }, 
            'splits': op_splits,
            'matched_check': matched_check_info 
        }

        conn.close()
        conn = None

        return render_template('review_bank.html', actions=[operation_details])
        
    except Exception as e:
        flash(f"Calculation Error: {e}", "danger")
        return redirect(url_for('reconciliation'))
    finally:
        if conn: conn.close()
# Finalization route: create invoices/sales from reviewed split data and show success output.
import json

@app.route('/finalize_bank_invoices', methods=['POST'])
@login_required
def finalize_bank_invoices():
    # 🔥 SINGLE CONNECTION
    conn = database.get_db_connection() 
    conn.row_factory = sqlite3.Row
    
    try:
        ops_json = request.form.getlist('op_data[]')
        if not ops_json:
            return redirect(url_for('reconciliation'))

        generated_ids = [] 
        try:
            conn.execute("ALTER TABLE invoices ADD COLUMN internal_id TEXT")
            conn.execute("ALTER TABLE scanned_checks ADD COLUMN internal_id TEXT")
        except: pass 

        invoice_counters = {}
        parsed_ops = [json.loads(s) for s in ops_json]

        # 4. MAIN PROCESSING LOOP
        for op in parsed_ops:
            orig = op['original_op'] 
            
            # --- Tracking ID Lookup ---
            bank_op_row = conn.execute("""
                SELECT * FROM bank_operations 
                WHERE amount = ? AND operation_date = ? AND status = 'UNMATCHED' 
                LIMIT 1
            """, (orig['amount'], orig['date'])).fetchone()
            
            if bank_op_row:
                bank_dict = dict(bank_op_row)
                master_internal_id = bank_dict.get('internal_id', 'TRX-NEW')
                bank_op_id = bank_dict['id']
            else:
                master_internal_id = orig.get('internal_id', 'TRX-MANUAL')
                bank_op_id = orig.get('bank_op_id')

            # --- Generate Invoices ---
            for index, split in enumerate(op['splits']):
                op_date_str = orig['date']
                year_month = op_date_str[:7].replace('-', '/')
                prefix = f"FA {year_month}"
                
                if prefix not in invoice_counters:
                    last_inv = conn.execute("SELECT invoice_number FROM invoices WHERE invoice_number LIKE ? ORDER BY invoice_number DESC LIMIT 1", (f"{prefix}-%",)).fetchone()
                    invoice_counters[prefix] = int(last_inv['invoice_number'].split('-')[-1]) if last_inv else 0
                    
                invoice_counters[prefix] += 1
                inv_no = f"{prefix}-{str(invoice_counters[prefix]).zfill(3)}"
                
                conn.execute("""
                    INSERT INTO invoices (invoice_number, client_name, total_ttc, created_date, status, 
                                        bank_operation_id, part_no, total_parts, internal_id) 
                    VALUES (?, ?, ?, ?, 'PAID', ?, ?, ?, ?)
                """, (inv_no, orig['description'], split['final_ttc'], orig['date'], bank_op_id, index+1, len(op['splits']), master_internal_id))
                
                # 🔥 DIRECT DATABASE DEDUCTION (Bulldozer Match by Exact Stock ID)
                for item in split['items']:
                    if 'stock_id' in item:
                        conn.execute('''INSERT INTO sales (transaction_id, item_id, item_name, quantity_sold, cost_mad, price_usd, sale_date) 
                                        VALUES (?, ?, ?, ?, ?, ?, datetime('now'))''', 
                                     (inv_no, item['stock_id'], item['name'], item['qty'], item['price_ttc'], item.get('price_usd', 0)))
                        conn.execute('UPDATE stock SET quantity = quantity - ? WHERE id = ?', (item['qty'], item['stock_id']))
                    else:
                        # Fallback just in case
                        database.record_sale_fifo(item['name'], item['price_ttc'], item['qty'], inv_no, conn)
                
                generated_ids.append(inv_no)
            
            # --- Status Updates ---
            if bank_op_id:
                conn.execute("UPDATE bank_operations SET status = 'MATCHED' WHERE id = ?", (bank_op_id,))
            
            if 'matched_check' in op and op['matched_check']:
                chk_id = op['matched_check']['id']
                conn.execute("UPDATE scanned_checks SET status = 'MATCHED', internal_id = ? WHERE id = ?", (master_internal_id, chk_id))

        # 🔥 Floating Point Cleanup (Final Sweep)
        conn.execute("DELETE FROM stock WHERE quantity <= 0.001")
        
        conn.commit() 
        return render_template('sale_success.html', invoices=generated_ids)
        
    except Exception as e:
        if conn: conn.rollback()
        print(f"Finalize Error: {e}")
        flash(f"Error processing invoices: {str(e)}", "danger")
        return redirect(url_for('reconciliation'))
    finally:
        if conn: conn.close()

@app.route('/new_sale')
@login_required
def new_sale():
    # Load all available stock entries to populate the item dropdown.
        all_items = database.get_consolidated_stock()
        return render_template('new_sale.html', stock_items=all_items)




@app.route('/process_sale', methods=['POST'])
@login_required
def process_sale():
    try:
        item_data = request.form.get('item_data') 
        qty_to_sell = float(request.form.get('qty'))
        client_name = request.form.get('client_name', 'WALK-IN CLIENT').upper()
        
        item_name, cost_mad = item_data.split('|')
        cost_mad = float(cost_mad)
        
        # ==============================================================
        # 🔥 THE ULTIMATE FIX: STRICT STOCK BLOCKER
        # Invoice bananay se pehle godown check karo!
        # ==============================================================
        available_qty = database.get_total_qty_by_name_and_cost(item_name, cost_mad)
        
        if qty_to_sell > available_qty:
            # Agar demand zyada hai aur stock kam, toh foran process rok do!
            flash(f"🚨 SALE BLOCKED: {item_name} ka stock kam hai! (Godown mein: {available_qty}, Aapki Demand: {qty_to_sell}). Pehle stock add karein.", "danger")
            return redirect(request.referrer or url_for('new_sale'))
        # ==============================================================
        
        total_ttc = qty_to_sell * cost_mad
        
        # Dynamic split logic: keep each invoice under threshold while preserving total amount.
        limit = 20000.0
        safe_chunk = 19500.0
        invoice_parts = []
        
        remaining_balance = total_ttc
        
        if remaining_balance > limit:
            while remaining_balance > 0:
                if remaining_balance > limit:
                    invoice_parts.append(safe_chunk)
                    remaining_balance -= safe_chunk
                else:
                    invoice_parts.append(round(remaining_balance, 2))
                    remaining_balance = 0
        else:
            invoice_parts = [total_ttc]

        generated_ids = []
        total_parts = len(invoice_parts)
        
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row

        # Find latest monthly sequence to generate next invoice identifiers.
        now = datetime.now()
        month_str = now.strftime("%Y/%m") # 🔥 NAYA FORMAT: 2026/03
        prefix = f"FA {month_str}"
        
        last_inv = conn.execute("""
            SELECT invoice_number FROM invoices 
            WHERE invoice_number LIKE ? 
            ORDER BY invoice_number DESC LIMIT 1
        """, (f"{prefix}-%",)).fetchone()

        base_count = int(last_inv['invoice_number'].split('-')[-1]) if last_inv else 0

        # Create one invoice row per calculated part amount.
        for index, amt in enumerate(invoice_parts):
            part_no = index + 1 
            inv_no = f"{prefix}-{str(base_count + part_no).zfill(3)}" # 🔥 FA 2026/03-001
            
            conn.execute("""
                INSERT INTO invoices (invoice_number, client_name, total_ttc, created_date, status, part_no, total_parts) 
                VALUES (?, ?, ?, ?, 'UNPAID', ?, ?)
            """, (inv_no, client_name, amt, now.strftime("%Y-%m-%d %H:%M:%S"), part_no, total_parts))
            
            generated_ids.append(inv_no)

        conn.commit()
        conn.close()

        # Record stock movement
        database.record_sale_fifo(item_name, cost_mad, qty_to_sell, generated_ids[0])
        
        return render_template('sale_success.html', invoices=generated_ids)

    except Exception as e:
        print(f"CRITICAL ERROR: {e}")
        flash(f"Error processing sale: {str(e)}", "danger")
        return redirect(request.referrer or url_for('new_sale'))
@app.route('/upload_page')
@login_required
def index():
        return render_template('index.html')

@app.route('/calculate', methods=['POST'])
@login_required
def calculate():
    try:
        # 1. Inputs uthayen (Strictly from Gov Doc / User Form)
        f_val = float(request.form.get('freight_a', 0))
        f_curr = request.form.get('freight_currency', 'USD')
        b_mad = float(request.form.get('logistics_b', 0))
        c_mad = float(request.form.get('douane_c', 0))
        ex_rate = float(request.form.get('exchange_rate', 10.5))

        # 2. Freight Currency Check
        if f_curr == 'USD':
            freight_mad = f_val * ex_rate
        else:
            freight_mad = f_val

        # Total ABC (Activity Based Costing) in MAD
        total_abc_mad = freight_mad + b_mad + c_mad
        
        # 3. 🔥 THE TRUE COST ACCOUNTING FIX 🔥
        original_names = request.form.getlist('original_names[]')
        confirmed_names = request.form.getlist('item_names[]')
        qtys = [float(q) for q in request.form.getlist('item_qtys[]')]
        prices_usd = [float(p) for p in request.form.getlist('item_prices[]')]
        
        # Step A: Strictly Pure Sum of Articles (Manufacturer ka freight/total ignore)
        total_pure_articles_usd = sum(q * p for q, p in zip(qtys, prices_usd))
        
        results = []
        for orig, n, q, p_usd in zip(original_names, confirmed_names, qtys, prices_usd):
            if q <= 0: continue
            
            # Step B: True Base Cost in MAD (Strictly on Gov Doc Rate)
            base_cost_mad = p_usd * ex_rate
            
            # Step C: Proportional ABC Distribution based on Item's Pure Weight
            item_total_usd = q * p_usd
            weight_percentage = item_total_usd / total_pure_articles_usd if total_pure_articles_usd > 0 else 0
            
            total_abc_for_this_item = weight_percentage * total_abc_mad
            unit_abc_share = total_abc_for_this_item / q
            
            # Step D: Final Unit Cost + 5% Profit Margin
            final_unit_cost = base_cost_mad + unit_abc_share
            final_unit_cost_with_margin = round(final_unit_cost * 1.05, 2)
            
            results.append({
                'name': n.strip().upper(),
                'quantity': q,
                'price_usd': p_usd,
                'cost_mad': final_unit_cost_with_margin
            })
        
        # Database mein naya Container (Batch) banayen
        uploaded_file_name = session.get('last_uploaded_file', f"FILE-{datetime.now().strftime('%d-%m-%Y')}")
        batch_id = database.create_new_batch(uploaded_file_name)
        
        database.save_stock_batch(results, batch_id)
        
        session.pop('last_uploaded_file', None) 
        return redirect(url_for('dashboard'))
            
    except Exception as e:
        print(f"❌ ERROR in Calculate: {e}")
        return f"Error: {str(e)}"

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    doc_type = request.form.get('doc_type', 'factory')
    if 'file' not in request.files: return redirect(url_for('index'))
    file = request.files['file']
    if file.filename == '': return redirect(url_for('index'))

    # =========================================================
    # 🔥 THE ULTIMATE FIX: DATA-LEVEL DUPLICATE CHECK (HASHING)
    # =========================================================
    if doc_type == 'factory':
        # 1. File ka data parh kar uska Digital Fingerprint (Hash) banayen
        file_content = file.read()
        file_hash = hashlib.md5(file_content).hexdigest()
        
        # ⚠️ BOHOT ZAROORI: File parhne ke baad pointer wapas start par layen
        # Warna AI Engine ko aagay khali file milegi aur error aayega!
        file.seek(0) 

        conn = database.get_db_connection()
        
        # Database mein table banayen (Agar pehle se nahi bani hui)
        conn.execute("CREATE TABLE IF NOT EXISTS document_hashes (hash TEXT PRIMARY KEY, filename TEXT, upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        
        # Check karein ke kya yeh data (Hash) pehle se system mein hai?
        existing_doc = conn.execute("SELECT filename FROM document_hashes WHERE hash = ?", (file_hash,)).fetchone()
        
        if existing_doc:
            conn.close()
            # Agar data same hai, toh RED color mein warning dein
            flash("This is already in the system, you are uploading a duplicate.", "danger")
            return redirect(url_for('index'))
            
        # Agar nayi file hai toh uske Hash ko Database mein save kar lein
        conn.execute("INSERT INTO document_hashes (hash, filename) VALUES (?, ?)", (file_hash, file.filename))
        conn.commit()
        conn.close()
    # =========================================================

    # Agar duplicate nahi hai toh normally folder mein save karein
    # Agar duplicate nahi hai toh normally folder mein save karein
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    file.save(file_path)
    
    #  THE FIX: File ka naam session mein save kar lo taake Calculate wale function ko mil jaye
    session['last_uploaded_file'] = file.filename

  # Flow 1: Factory invoice OCR/extraction and editable review payload.

  # Flow 1: Factory invoice OCR/extraction and editable review payload.
    if doc_type == 'factory':
        # 1) Start timer to capture AI processing duration.
        import time
        start_time = time.time()
        
        # 2) Extract structured items from uploaded document using AI engine.
        ai_result, accuracy = ai_engine.get_items_from_image(file_path)
        
        # Safety check if AI API times out or fails
        if ai_result is None:
            proc_time = round(time.time() - start_time, 2)
            database.log_ai_activity(file.filename, 0.0, proc_time, "FAILED - TIMEOUT")
            flash("AI Engine is currently overloaded or timed out. Please try again.", "danger")
            return redirect(url_for('index')) # Redirect back to upload page
        
        # 3) Stop timer and compute end-to-end processing time.
        proc_time = round(time.time() - start_time, 2)
        
        # Persist AI audit details (filename, score, elapsed time, status) for dashboard analytics.
        database.log_ai_activity(file.filename, accuracy, proc_time, "SUCCESS")

        processed_items = []
        for item in ai_result.get('items', []):
            master_name, status = database.get_master_name(item['name'])
            processed_items.append({
                'name': master_name, 
                'qty': item['qty'],
                'price': item['price'], 
                'total': item['total'], 
                'status': status
            })
            
        all_products = database.get_all_product_names()
        
        # =================================================================
        # 🔥 THE NEW FIX: DATABASE SE PURANI COSTS (ABC) & RATE UTHAO
        # =================================================================
        conn = database.get_db_connection()
        
        # 1. Latest Exchange Rate
        rate_row = conn.execute("SELECT value FROM settings WHERE key = 'exchange_rate'").fetchone()
        current_exchange_rate = float(rate_row['value']) if rate_row else 10.50

        # 2. Function to get the latest saved cost by category
        def get_latest_cost(cost_type):
            row = conn.execute("SELECT amount FROM related_costs WHERE cost_type = ? ORDER BY id DESC LIMIT 1", (cost_type,)).fetchone()
            return float(row['amount']) if row else 0.0

        db_freight = get_latest_cost('freight_a')
        db_logistics = get_latest_cost('logistics_b')
        db_douane = get_latest_cost('douane_c')
        
        conn.close()

        # =================================================================
        # 🔥 THE CLIENT FIX: STRICTLY IGNORE MANUFACTURER FREIGHT
        # Factory invoice ka freight (ai_freight) reject kar diya gaya hai!
        # Sirf Gov Doc (DB) se aane wala Asli Freight aur Rate use hoga.
        # =================================================================
        final_freight = db_freight
        
        return render_template('edit_data.html', 
                               items=processed_items, 
                               all_products=all_products,
                               freight=final_freight,          # 🔥 Auto-Fill Smart Freight
                               logistics=db_logistics,         # 🔥 Auto-Fill Logistics
                               douane=db_douane,               # 🔥 Auto-Fill Customs
                               tva=ai_result.get('tva', 0.0), 
                               other_taxes=ai_result.get('other_taxes', 0.0),
                               total_ttc_ai=ai_result.get('total_ttc_ai', 0.0),
                               accuracy=accuracy,
                               bank_val=0,
                               exchange_rate=current_exchange_rate
                               )
   
    # Flow 2: Costs document extraction (freight/customs/logistics).
    elif doc_type == 'costs':
        # 🔥 FIX: Ab 5 variables unpack honge (exchange_rate add kiya gaya hai)
        category, amount, date, payer_name, exchange_rate = ai_engine.extract_financials(file_path)
        
        # Debug trace for quick verification in terminal.
        print(f"DEBUG: AI identified this as {category} | Exchange Rate: {exchange_rate}")
        
        # 🔥 NEW LOGIC: Agar AI ko DUM doc se exchange rate mil gaya hai, toh DB mein save karein
        if exchange_rate > 0:
            try:
                conn = database.get_db_connection()
                # Settings table mein naya rate save/update karein
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('exchange_rate', ?)", (str(exchange_rate),))
                conn.commit()
                conn.close()
                print(f"[✅ SUCCESS] Official DUM Exchange Rate ({exchange_rate}) saved to database!")
            except Exception as e:
                print(f"[❌ DB ERROR] Failed to save exchange rate: {e}")

        # Send inferred category and data to preselect dropdown in the edit form.
        return render_template('edit_costs.html', 
                               amount=amount, 
                               category=category, 
                               date=date, 
                               payer=payer_name,
                               exchange_rate=exchange_rate)  # Ye rate template mein bhi bhej diya
    # Flow 3: Bank Statements (Bulk Extraction)
    elif doc_type == 'bank':
        
        
        # 🔥 FIX: extract_financials ki jagah extract_bank_operations lagana hai!
        transactions = ai_engine.extract_bank_operations(file_path)

        if not transactions or len(transactions) == 0:
            flash("AI could not extract bank operations. Please check the document.", "danger")
            return redirect(url_for('index'))

        # Seedha naye "Bulk Review" table par bhejain
        return render_template('verify_bank_statement.html', transactions=transactions)

@app.route('/save_landed_cost', methods=['POST'])
@login_required
def save_landed_cost():
    try:
        amount = float(request.form.get('amount', 0))
        category = request.form.get('cost_category')
        
        # 🔥 THE FIX: HTML Form se Exchange Rate pakro
        ex_rate = request.form.get('exchange_rate')
        
        session[category] = amount
        
        conn = database.get_db_connection()
        
        # 🔥 THE FIX: Agar user ne rate dala hai, toh usay Settings table mein UPDATE kar do
        if ex_rate and float(ex_rate) > 0:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('exchange_rate', ?)", (str(float(ex_rate)),))
            
        # Save manual landed cost record with explicit column mapping for traceability.
        conn.execute('''
            INSERT INTO related_costs (cost_type, amount, transaction_id, upload_date) 
            VALUES (?, ?, ?, ?)
        ''', (category, amount, 'Manual Upload', datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
        
        return redirect(url_for('dashboard'))
    except Exception as e:
        return f"Database Error: {str(e)}"
@app.route('/confirm_bank_entry', methods=['POST'])
@login_required
def confirm_bank_entry():
    amount = float(request.form.get('amount', 0))
    date = request.form.get('date')
    # Store payer name in description so reconciliation can match by text context.
    payer_name = request.form.get('description', 'Unknown Client').strip().upper()
    
    conn = database.get_db_connection()
    conn.execute('''
        INSERT INTO bank_operations (operation_date, amount, description, status) 
        VALUES (?, ?, ?, 'UNMATCHED')
    ''', (date, amount, payer_name))
    conn.commit()
    conn.close()
    
    # Redirect directly to reconciliation so the newly created unmatched operation is immediately visible.
    return redirect(url_for('reconciliation'))
@app.route('/generate_invoice/<int:sale_id>')
@login_required
def generate_invoice(sale_id):
    # Fetch one sale row as source data for invoice rendering.
    sale = database.get_sale_by_id(sale_id)
    
    if not sale:
        return "Error: Invoice ka record nahi mila."

    # Compute invoice totals expected by the professional invoice template.
    total_ttc = sale['quantity_sold'] * sale['cost_mad']
    ht = total_ttc / 1.20
    tva = total_ttc - ht

    # Provide both quantity keys to satisfy legacy/new template bindings.
    items = [{
        'item_name': sale['item_name'],
        'quantity': sale['quantity_sold'],
        'quantity_sold': sale['quantity_sold'], # Required by template expressions.
        'price_mad': sale['cost_mad'],
        'cost_mad': sale['cost_mad'],           # Keep explicit key to avoid missing-field template errors.
        'total_mad': total_ttc
    }]

    # Build response payload from sale object (single-source-of-truth for this route).
    batch = {
        'ref_number': f"TRX-{sale.get('transaction_id', sale.get('id', sale_id))}", 
        'client_name': sale.get('client_name', 'WALK-IN CLIENT'),
        'items': items,
        'total_ht': round(ht, 2),
        'tva': round(tva, 2),
        'total_ttc': round(total_ttc, 2),
        'date': sale.get('sale_date', ''),
        
        # Static defaults for invoice footer/payment details.
        'payment_mode': 'Virement Bancaire',   
        'bank_name': 'Virement Bancaire / Espèces', 
        'is_report': False 
    }

    return render_template('invoice_professional.html', batch=batch)

# Route: Delete one stock item by normalized name.
@app.route('/delete_stock/<path:item_name>')
@login_required
def delete_stock(item_name):
    conn = database.get_db_connection()
    # Normalize case/whitespace before delete to match stored item naming variants.
    conn.execute("DELETE FROM stock WHERE TRIM(UPPER(name)) = ?", (item_name.strip().upper(),))
    conn.commit()
    conn.close()
    return redirect(url_for('dashboard'))

@app.route('/delete_sale/<path:inv_no>')
@login_required
def delete_sale(inv_no):
    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Load invoice clicked by user.
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_number = ?", (inv_no,)).fetchone()
        
        if invoice:
            
            # Delete sales and invoices for the whole split group (same created_date).
            conn.execute("DELETE FROM sales WHERE transaction_id IN (SELECT invoice_number FROM invoices WHERE created_date = ?)", (invoice['created_date'],))
            conn.execute("DELETE FROM invoices WHERE created_date = ?", (invoice['created_date'],))
            
            conn.commit()
        
        conn.close()
        return redirect(url_for('dashboard'))
    except Exception as e:
        print(f"Delete Error: {e}")
        return redirect(url_for('dashboard'))
@app.route('/clear_all_stock')  # Route endpoint used by dashboard clear-stock action.
@login_required
def clear_all_stock():         # Handler function that performs full stock truncation.
    database.clear_all_stock()
    return redirect(url_for('dashboard')) # Return user to dashboard after cleanup.

@app.route('/clear_sales')
@login_required
def clear_sales():
    try:
        conn = database.get_db_connection()
        
        # 1) Remove all sales records first.
        conn.execute("DELETE FROM sales")
        
        # 2) Remove all invoices (including split parts).
        conn.execute("DELETE FROM invoices")
        
        # Reset SQLite autoincrement sequences so numbering restarts from initial values.
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('sales', 'invoices', 'bank_operations')")
        
        conn.commit()
        conn.close()
        return redirect(url_for('dashboard'))
    except Exception as e:
        print(f"Clear Sales Error: {e}")
        return redirect(url_for('dashboard'))

@app.route('/generate_monthly_pdf')
@login_required
def generate_monthly_pdf():
    month = request.args.get('month')
    year = request.args.get('year')
  
    if not month or not year:
        return "Error: Mahina (Month) ya Saal (Year) select nahi kiya gaya."

    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        formatted_month = str(month).zfill(2)
        
        # 🔥 THE FIX: Sirf unhi sales ko uthao jinki Invoices waqai exist karti hain (JOIN logic)
        # Is se orphan ya purani deleted sales bilkul ignore ho jayengi!
        query = """
            SELECT s.item_name, s.quantity_sold, s.cost_mad 
            FROM sales s
            JOIN invoices i ON s.transaction_id = i.invoice_number
            WHERE strftime('%m', i.created_date) = ? 
            AND strftime('%Y', i.created_date) = ?
        """
        
        valid_items = conn.execute(query, (formatted_month, str(year))).fetchall()
        conn.close()

        if not valid_items:
            flash(f"No valid sales found for the month {formatted_month}-{year}.", "warning")
            return redirect(url_for('dashboard'))

        # Items ko Name aur Price ke hisaab se group karna taake PDF saaf lagay
        item_map = {}
        total_ht_calculated = 0
        
        for row in valid_items:
            name = row['item_name']
            qty = row['quantity_sold']
            price_ttc = row['cost_mad']
            price_ht = price_ttc / 1.20
            
            key = f"{name}_{price_ttc:.2f}"
            
            if key in item_map:
                item_map[key]['qty'] += qty
                item_map[key]['total_ht'] += (qty * price_ht)
            else:
                item_map[key] = {
                    'name': name,
                    'qty': qty,
                    'price_ht': price_ht,
                    'total_ht': (qty * price_ht)
                }
            
            total_ht_calculated += (qty * price_ht)

        # PDF Template ke liye list banayen
        formatted_items = []
        for data in item_map.values():
            formatted_items.append({
                'item_name': data['name'],
                'quantity_sold': data['qty'],
                'cost_mad': data['price_ht'], 
                'total_mad': data['total_ht']
            })

        # Exact TTC aur TVA calculate karein
        total_ttc_calculated = total_ht_calculated * 1.20
        tva_calculated = total_ttc_calculated - total_ht_calculated

        batch = {
            'ref_number': f"REP-{year}-{formatted_month}",
            'client_name': f"Rapport Mensuel ({formatted_month}/{year})",
            'items': formatted_items,
            'total_ht': round(total_ht_calculated, 2),
            'tva': round(tva_calculated, 2),
            'total_ttc': round(total_ttc_calculated, 2),
            'date': datetime.now().strftime("%d-%m-%Y"),
            'is_report': True 
        }

        return render_template('invoice_professional.html', batch=batch)
        
    except Exception as e:
        print(f"MONTHLY REPORT ERROR: {e}")
        return f"Error generating monthly report: {e}", 500
@app.route('/reconciliation', methods=['GET', 'POST'])
@login_required
def reconciliation():
    suggestions = []
    search_amount = request.form.get('amount')
    search_desc = request.form.get('description', '') 
    search_date = request.form.get('op_date', '')  
    
    unmatched_ops = database.get_unmatched_bank_ops()

    conn = database.get_db_connection()
    conn.row_factory = sqlite3.Row
    
    try:
        # 🔥 OPTIMIZATION: Ab database se sirf "PENDING" checks aayenge. 
        # Matched checks ab History page par shift ho gaye hain!
        scanned_checks = conn.execute("SELECT * FROM scanned_checks WHERE status = 'PENDING' ORDER BY date DESC").fetchall()
    except:
        scanned_checks = []

    matched_pending_checks = [] 

    if request.method == 'POST' and search_amount:
        amt = float(search_amount)
        
        # --- Existing Invoice Search Logic ---
        query = "SELECT * FROM invoices WHERE status = 'UNPAID' AND total_ttc BETWEEN ? AND ?"
        results = list(conn.execute(query, (amt - 5, amt + 5)).fetchall())

        if not results:
            sales_query = """
                SELECT s.*, i.client_name, i.created_date 
                FROM sales s
                JOIN invoices i ON s.transaction_id = i.invoice_number
                WHERE (s.quantity_sold * s.cost_mad) BETWEEN ? AND ?
            """
            matched_sales = conn.execute(sales_query, (amt - 5, amt + 5)).fetchall()
            for sale in matched_sales:
                inv_query = "SELECT * FROM invoices WHERE client_name = ? AND created_date = ? AND status = 'UNPAID'"
                linked_invoices = conn.execute(inv_query, (sale['client_name'], sale['created_date'])).fetchall()
                for inv in linked_invoices:
                    inv_dict = dict(inv)
                    inv_dict['client_name'] = f"{inv_dict['client_name']} (Split Part)"
                    existing_inv_numbers = [dict(r).get('invoice_number') for r in results]
                    if inv_dict['invoice_number'] not in existing_inv_numbers:
                        results.append(inv_dict)
                        
        for inv in results:
            inv_dict = dict(inv)
            try:
                score = calculate_confidence(inv_dict['client_name'], search_desc)
            except NameError:
                score = 0 
            inv_dict['confidence'] = score
            suggestions.append(inv_dict)

        # Multiple Check Search
        try:
            check_matches = conn.execute("SELECT * FROM scanned_checks WHERE status = 'PENDING' AND amount = ?", (amt,)).fetchall()
            
            if len(check_matches) == 1:
                matched_pending_checks.append(dict(check_matches[0]))
            elif len(check_matches) > 1:
                for c in check_matches:
                    client_name_clean = c['client_name'].replace(" ", "").upper()
                    search_desc_clean = search_desc.replace(" ", "").upper()
                    
                    if client_name_clean in search_desc_clean or search_desc_clean in client_name_clean:
                        matched_pending_checks.append(dict(c))
        except Exception as e:
            print(f"Error finding check: {e}")

    conn.close()
    suggestions.sort(key=lambda x: x.get('confidence', 0), reverse=True)
    
    return render_template('reconciliation.html', 
                           suggestions=suggestions, 
                           unmatched_ops=unmatched_ops, 
                           scanned_checks=scanned_checks,  
                           search_amount=search_amount,
                           search_description=search_desc,
                           search_date=search_date,
                           matched_pending_checks=matched_pending_checks)


# ==========================================
# 🔥 THE NEW ARCHIVE / HISTORY ROUTE
# ==========================================
@app.route('/history')
@login_required
def history():
    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1. Saari Invoices uthao
        invoices = conn.execute("SELECT * FROM invoices ORDER BY invoice_number DESC").fetchall()
        
        # 2. Sirf wo Checks uthao jo MATCHED ho chuke hain
        matched_checks = conn.execute("SELECT * FROM scanned_checks WHERE status = 'MATCHED' ORDER BY date DESC").fetchall()
        
        # 3. 🔥 THE FIX: Sirf wo Bank Entries uthao jo MATCHED ho chuki hain
        matched_ops = conn.execute("SELECT * FROM bank_operations WHERE status = 'MATCHED' ORDER BY operation_date DESC").fetchall()
        
        conn.close()
        
        # Teeno cheezein template ko bhej do
        return render_template('history.html', 
                               invoices=invoices, 
                               matched_checks=matched_checks, 
                               matched_ops=matched_ops)
                               
    except Exception as e:
        print(f"History Error: {e}")
        return f"Error loading history: {e}"
@app.route('/confirm_match/<int:inv_id>', methods=['POST'])
@login_required
def confirm_match(inv_id):
    try:
        scanned_amount = float(request.form.get('amount', 0))
        op_date = request.form.get('date') or datetime.now().strftime("%Y-%m-%d")
        
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Load the exact invoice selected by the user action.
        target_inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (inv_id,)).fetchone()
        if not target_inv: 
            conn.close()
            return "Error: Invoice not found"

        # 2) First settle the clicked invoice, then try related split parts if funds remain.
        remaining_cash = scanned_amount
        paid_refs = []

        # Apply payment tolerance of 2 DH to absorb minor rounding differences.
        if remaining_cash >= (target_inv['total_ttc'] - 2):
            conn.execute("UPDATE invoices SET status = 'PAID' WHERE id = ?", (inv_id,))
            remaining_cash -= target_inv['total_ttc']
            paid_refs.append(target_inv['invoice_number'])
            
            # 3) If balance remains, continue paying unpaid parts of the same split group.
            related_parts = conn.execute("""
                SELECT * FROM invoices 
                WHERE client_name = ? AND created_date = ? AND status = 'UNPAID' AND id != ?
                ORDER BY part_no ASC
            """, (target_inv['client_name'], target_inv['created_date'], inv_id)).fetchall()

            for part in related_parts:
                if remaining_cash >= (part['total_ttc'] - 2):
                    conn.execute("UPDATE invoices SET status = 'PAID' WHERE id = ?", (part['id'],))
                    remaining_cash -= part['total_ttc']
                    paid_refs.append(part['invoice_number'])
                else:
                    break
        
        # 4) Final bank-operation logging/update for matched payment event.
        if len(paid_refs) > 0:
            status_note = f"MATCHED | Paid: {', '.join(paid_refs)}"
            if remaining_cash > 5:
                status_note = f"EXCESS PAYMENT | Client: {target_inv['client_name']} | Ref: {target_inv['invoice_number']} | Extra: {round(remaining_cash, 2)} DH"
            
            # Smart update logic: if an unmatched operation exists with near-identical amount, update it in place.
            # ABS tolerance avoids floating-point precision edge cases.
            unmatched = conn.execute("""
                SELECT id FROM bank_operations 
                WHERE status = 'UNMATCHED' AND ABS(amount - ?) < 0.1 
                LIMIT 1
            """, (scanned_amount,)).fetchone()

            if unmatched:
                # Convert existing unmatched row to MATCHED so reconciliation queue stays clean.
                conn.execute("""
                    UPDATE bank_operations 
                    SET status = 'MATCHED', description = ?, operation_date = ?
                    WHERE id = ?
                """, (status_note, op_date, unmatched['id']))
            else:
                # If no unmatched row exists (e.g., manual flow), create a fresh matched operation record.
                conn.execute("""
                    INSERT INTO bank_operations (operation_date, amount, description, status) 
                    VALUES (?, ?, ?, 'MATCHED')
                """, (op_date, scanned_amount, status_note))
            
            conn.commit()
        else:
            print("DEBUG: Scanned amount was not enough to pay the target invoice.")

        conn.close()
        return redirect(url_for('dashboard'))

    except Exception as e:
        print(f"CRITICAL ERROR in confirm_match: {e}")
        return redirect(url_for('dashboard'))
@app.route('/add_manual_stock', methods=['POST'])
@login_required
def add_manual_stock():
    name = request.form.get('name').strip().upper()
    qty = float(request.form.get('qty', 0))
    raw_cost = float(request.form.get('cost_mad', 0)) # Factory/base cost entered by the user before margin.
    
    # Apply a fixed 5% margin to store selling cost in stock.
    final_cost_with_margin = round(raw_cost * 1.05, 2)
    
    # Build batch payload compatible with existing stock-save function.
    # USD price remains 0.0 because this is a local manual entry path.
    # Build batch payload compatible with existing stock-save function.
    # USD price remains 0.0 because this is a local manual entry path.
    results = [{
        'name': name, 
        'quantity': qty, 
        'price_usd': 0.0, 
        'cost_mad': final_cost_with_margin  # Persist the margin-adjusted MAD cost.
    }]
    
    # 🔥 THE FIX: Manual entry ke liye bhi ek Container (Batch) generate karein
    batch_name = f"MANUAL ENTRY ({datetime.now().strftime('%d %b %Y')})"
    batch_id = database.create_new_batch(batch_name)
    
    database.save_stock_batch(results, batch_id)
    
    return redirect(url_for('dashboard'))
@app.route('/quick_bank_scan', methods=['POST'])
@login_required
def quick_bank_scan():
    file = request.files['file']
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    file.save(file_path)
    
    try:
        # 1. AI extracts Check details (Name, Date, Amount)
        check_data = ai_engine.extract_check_details(file_path)
        
        # 2. Get all unmatched bank entries from DB
        conn = database.get_db_connection()
        unmatched_ops = conn.execute("SELECT * FROM bank_operations WHERE status = 'UNMATCHED'").fetchall()
        
        # 3. Use logic.py to find a match
        from logic import find_best_match
        # converting sqlite rows to dict for logic
        ops_list = [dict(row) for row in unmatched_ops]
        matches = find_best_match(check_data, ops_list)
        
        # 4. JSON response for frontend
        return jsonify({
            'check': check_data,
            'matches': matches,
            'status': 'success'
        })
    

    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        # 🔥 Ye line DB connection ko har haal mein close karegi
        if conn:
            conn.close()
    

@app.route('/scan_check_preview', methods=['POST'])
@login_required
def scan_check_preview():
    # Ye function database mein save nahi karega, sirf AI se parh kar wapis UI ko bhejega
    if 'file' not in request.files:
        return jsonify({'status': 'error', 'error': 'No file uploaded'})
    
    file = request.files['file']
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    file.save(file_path)
    
    try:
        check_data = ai_engine.scan_single_check(file_path) 
        if check_data and 'name' in check_data:
            return jsonify({'status': 'success', 'data': check_data})
        else:
            return jsonify({'status': 'error', 'error': 'Could not read properly.'})
    except Exception as e:
        return jsonify({'status': 'error', 'error': str(e)})

@app.route('/save_manual_check', methods=['POST'])
@login_required
def save_manual_check():
    # Ye function Manual Entry aur AI confirmed entry dono ko save karega
    try:
        name = request.form.get('name').upper()
        amt = float(request.form.get('amount', 0))
        date = request.form.get('date')
        ref = request.form.get('check_number', 'N/A')
        
        conn = database.get_db_connection()
        conn.execute('''
            INSERT INTO scanned_checks (client_name, amount, date, check_number, status)
            VALUES (?, ?, ?, ?, 'PENDING')
        ''', (name, amt, date, ref))
        conn.commit()
        conn.close()
        
        flash("Check saved successfully!", "success")
    except Exception as e:
        flash(f"Error saving check: {str(e)}", "danger")
        
    return redirect(url_for('reconciliation'))
    
    
# Helper: Generate next month-scoped invoice number.
def get_next_invoice_number():
    conn = database.get_db_connection()
    now = datetime.now()
    month_str = now.strftime("%Y-%m") # Example format: 2026-03.
    
    # Count existing invoices in current month to derive next sequence value.
    count = conn.execute("SELECT COUNT(*) FROM invoices WHERE created_date LIKE ?", (f"{month_str}%",)).fetchone()[0]
    conn.close()
    
    # Output format: FAC-YYYY-MM-SEQ (e.g., FAC-2026-03-001).
    return f"FAC-{now.strftime('%Y-%m')}-{str(count + 1).zfill(3)}"

@app.route('/view_invoice/<path:inv_no>')
@login_required
def view_invoice(inv_no):
    conn = database.get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # 1) Load invoice header details.
    invoice = conn.execute("SELECT * FROM invoices WHERE invoice_number = ?", (inv_no,)).fetchone()
    if not invoice:
        conn.close()
        return f"Error: Invoice {inv_no} not found."

    # 2) Load invoice items; for split parts without rows, fallback to part 1.
    items_db = conn.execute("SELECT * FROM sales WHERE transaction_id = ?", (inv_no,)).fetchall()
    if not items_db and invoice['total_parts'] > 1:
        part1_inv = conn.execute("SELECT invoice_number FROM invoices WHERE client_name = ? AND created_date = ? AND part_no = 1", (invoice['client_name'], invoice['created_date'])).fetchone()
        if part1_inv:
            items_db = conn.execute("SELECT * FROM sales WHERE transaction_id = ?", (part1_inv['invoice_number'],)).fetchall()

    # 🔥 THE NEW FIX: Consolidate duplicate items (FIFO batches) into single lines
    consolidated_items = {}
    for row in items_db:
        name = row['item_name']
        true_ht_price = row['cost_mad'] / 1.20
        # Create a unique key for grouping by Name and Price
        key = f"{name}_{true_ht_price:.2f}"

        if key in consolidated_items:
            consolidated_items[key]['quantity_sold'] += row['quantity_sold']
            consolidated_items[key]['total_mad'] += (row['quantity_sold'] * true_ht_price)
        else:
            consolidated_items[key] = {
                'item_name': name,
                'quantity_sold': row['quantity_sold'],
                'cost_mad': true_ht_price,
                'total_mad': row['quantity_sold'] * true_ht_price
            }

    formatted_items = []
    total_items_ht = 0
    
    # List consolidated items
    for item in consolidated_items.values():
        formatted_items.append(item)
        total_items_ht += item['total_mad']
    
    # Split invoice rendering strategy (Adjustment Line)
    if invoice['total_parts'] > 1:
        true_ht_total = invoice['total_ttc'] / 1.20
        adjustment_ht = true_ht_total - total_items_ht
        
        # Add deduction/adjustment line if math is unbalanced
        if abs(adjustment_ht) > 0.01:
            if adjustment_ht > 0:
                line_name = "Ajustement de Solde (Régularisation du montant manquant)"
            else:
                line_name = f"Ajustement de fractionnement (Déduction pour la Partie {invoice['part_no']} sur {invoice['total_parts']})"

            formatted_items.append({
                'item_name': line_name,
                'quantity_sold': 1,
                'cost_mad': adjustment_ht,      
                'total_mad': adjustment_ht      
            })

    # Final financial calculations
    total_ttc = invoice['total_ttc']
    ht = total_ttc / 1.20
    tva = total_ttc - ht

    batch = {
        'ref_number': invoice['invoice_number'], 
        'client_name': invoice['client_name'],
        'items': formatted_items,
        'total_ht': round(ht, 2),
        'tva': round(tva, 2),
        'total_ttc': round(total_ttc, 2),
        'date': invoice['created_date'],
        'is_report': False 
    }

    conn.close()
    return render_template('invoice_professional.html', batch=batch)

@app.route('/resolve_excess/<int:op_id>')
@login_required
def resolve_excess(op_id):
    try:
        conn = database.get_db_connection()
        # Mark overpayment entry as resolved so it no longer appears in action-required dashboard list.
        conn.execute("UPDATE bank_operations SET status = 'RESOLVED' WHERE id = ?", (op_id,))
        conn.commit()
        conn.close()
        return redirect(url_for('dashboard'))
    except Exception as e:
        print(f"Resolve Error: {e}")
        return redirect(url_for('dashboard'))
    
@app.route('/ai_audit_logs')
@login_required
def ai_audit_logs():
    conn = database.get_db_connection()
    conn.row_factory = sqlite3.Row
    
    # Fetch complete AI log history (not limited to dashboard top 5).
    all_logs = conn.execute("SELECT * FROM ai_logs ORDER BY upload_date DESC").fetchall()
    conn.close()
    
    return render_template('ai_logs_full.html', logs=all_logs) 

# Route: delete a single AI audit log entry.
@app.route('/delete_ai_log/<int:log_id>')
@login_required
def delete_ai_log(log_id):
    conn = database.get_db_connection()
    conn.execute('DELETE FROM ai_logs WHERE id = ?', (log_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('ai_audit_logs'))

# Route: clear all AI audit logs.
@app.route('/clear_ai_logs')
@login_required
def clear_ai_logs():
    conn = database.get_db_connection()
    conn.execute('DELETE FROM ai_logs')
    # Reset autoincrement so new AI logs start again from initial sequence value.
    conn.execute("DELETE FROM sqlite_sequence WHERE name = 'ai_logs'")
    conn.commit()
    conn.close()
    return redirect(url_for('ai_audit_logs'))

@app.route('/confirm_bulk_bank_entries', methods=['POST'])
@login_required
def confirm_bulk_bank_entries():
    try:
        dates = request.form.getlist('dates[]')
        descriptions = request.form.getlist('descriptions[]')
        original_descriptions = request.form.getlist('original_descriptions[]') # 🔥 NEW: Catch Original Description
        amounts = request.form.getlist('amounts[]')
        types = request.form.getlist('types[]')

        conn = database.get_db_connection()
        
        # 🔥 GET TRACKING NUMBER: Har nayi entry ko unique ID dena
        trx_row = conn.execute("SELECT value FROM settings WHERE key = 'last_trx_id'").fetchone()
        current_trx_id = int(trx_row['value']) if trx_row else 1456 

        for d, desc, orig_desc, amt, t in zip(dates, descriptions, original_descriptions, amounts, types):
            current_trx_id += 1
            internal_id = f"TRX-{current_trx_id}"
            
            conn.execute('''
                INSERT INTO bank_operations (operation_date, amount, description, original_description, internal_id, type, status) 
                VALUES (?, ?, ?, ?, ?, ?, 'UNMATCHED')
            ''', (d, amt, desc.upper(), orig_desc, internal_id, t))
        
        # Save last Tracking ID
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_trx_id', ?)", (str(current_trx_id),))
        
        conn.commit()
        conn.close()

        flash(f"Successfully saved {len(dates)} entries!", "success")
        return redirect(url_for('reconciliation'))
    except Exception as e:
        return f"Error: {e}"


@app.route('/add_manual_bank_entry', methods=['POST'])
@login_required
def add_manual_bank_entry():
    try:
        desc = request.form.get('description', 'MANUAL ENTRY').upper()
        amt = float(request.form.get('amount', 0))
        date = request.form.get('op_date')
        op_type = request.form.get('type', 'TRANSFER')
        
        conn = database.get_db_connection()
        
        # 🔥 THE FIX: Generate NEW Internal ID for manual entry
        trx_row = conn.execute("SELECT value FROM settings WHERE key = 'last_trx_id'").fetchone()
        current_trx_id = int(trx_row['value']) if trx_row else 1456 
        current_trx_id += 1
        new_internal_id = f"TRX-{current_trx_id}"

        # Save with Internal ID
        conn.execute('''
            INSERT INTO bank_operations (operation_date, amount, description, type, internal_id, status) 
            VALUES (?, ?, ?, ?, ?, 'UNMATCHED')
        ''', (date, amt, desc, op_type, new_internal_id))
        
        # Update settings with new last ID
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_trx_id', ?)", (str(current_trx_id),))
        
        conn.commit()
        conn.close()
        
        flash(f"Manual Entry created with ID: {new_internal_id}", "success")
    except Exception as e:
        flash(f"Error adding manual entry: {str(e)}", "danger")
        
    return redirect(url_for('reconciliation'))

@app.route('/delete_check/<int:chk_id>', methods=['POST'])
@login_required
def delete_check(chk_id):
    try:
        conn = database.get_db_connection()
        conn.execute('DELETE FROM scanned_checks WHERE id = ?', (chk_id,))
        conn.commit()
        conn.close()
        flash("Check deleted successfully.", "success")
    except Exception as e:
        flash(f"Error deleting check: {e}", "danger")
    
    # 🔥 FIX: Agar user History page se aaya hai toh wahin bhejo, warna Reconciliation par
    return redirect(request.referrer or url_for('reconciliation'))

@app.route('/delete_operation/<int:op_id>', methods=['POST'])
@login_required
def delete_operation(op_id):
    try:
        conn = database.get_db_connection()
        conn.execute('DELETE FROM bank_operations WHERE id = ?', (op_id,))
        conn.commit()
        conn.close()
        flash("Entry deleted successfully.", "success")
    except Exception as e:
        flash(f"Error deleting entry: {e}", "danger")
    
    # 🔥 FIX: Jis page se delete kiya, wahin wapas jao
    return redirect(request.referrer or url_for('reconciliation'))

@app.route('/update_bank_entry_name/<int:op_id>', methods=['POST'])
@login_required
def update_bank_entry_name(op_id):
    new_name = request.form.get('new_name', '').strip().upper()
    if new_name:
        conn = database.get_db_connection()
        conn.execute('UPDATE bank_operations SET description = ? WHERE id = ?', (new_name, op_id))
        conn.commit()
        conn.close()
        flash("Client name successfully assigned to the transaction!", "success")
    return redirect(url_for('reconciliation'))

@app.route('/bulk_generate_invoices', methods=['POST'])
@login_required
def bulk_generate_invoices():
    op_ids = request.form.getlist('op_ids[]')
    
    if not op_ids:
        flash("No entries selected for mass generation.", "warning")
        return redirect(url_for('reconciliation'))

    # 🔥 ACTIVE CONNECTION
    conn = database.get_db_connection()
    conn.row_factory = sqlite3.Row 
    
    try:
        # =========================================================
        # 🔥 NEW: PRE-FLIGHT GLOBAL STOCK CHECK (THE ALL-OR-NOTHING GUARD)
        # =========================================================
        total_required_stock_amt = 0.0
        
        # 1. Pehle dekho ke required amount kitni hai (Sirf un checks ki jinhe stock chahiye)
        for op_id in op_ids:
            op_row = conn.execute("SELECT amount FROM bank_operations WHERE id = ? AND status = 'UNMATCHED'", (op_id,)).fetchone()
            if op_row:
                amt = op_row['amount']
                # Agar yeh kisi pending scanned check se match hota hai, toh isko stock nahi chahiye
                matching_check = conn.execute("SELECT id FROM scanned_checks WHERE amount = ? AND status = 'PENDING' LIMIT 1", (amt,)).fetchone()
                if not matching_check:
                    total_required_stock_amt += amt

        # 2. Phir dekho ke Godown mein total maal kitna hai
        stock_total_row = conn.execute("SELECT SUM(quantity * cost_mad) as total_val FROM stock WHERE quantity > 0.001").fetchone()
        total_godown_value = stock_total_row['total_val'] if stock_total_row and stock_total_row['total_val'] else 0.0
        
        # 3. Agar demand supply se zyada hai, toh wahin Block kar do!
        if total_required_stock_amt > total_godown_value:
            if abs(total_required_stock_amt - total_godown_value) > 10.0:
                flash(f"🚨 MASS GENERATE BLOCKED! You selected {round(total_required_stock_amt, 2)} DH, but Godown only has {round(total_godown_value, 2)} DH. Please uncheck some entries.", "danger")
                conn.close()
                return redirect(url_for('reconciliation'))
        # =========================================================

        success_count = 0
        success_checks = 0 
        failed_entries = []
        invoice_counters = {}
        total_money_processed = 0.0  

        for op_id in op_ids:
            op_row = conn.execute("SELECT * FROM bank_operations WHERE id = ? AND status = 'UNMATCHED'", (op_id,)).fetchone()
            if not op_row:
                continue
            
            op = dict(op_row)
            amt = op['amount']
            desc = op['description']
            date = op['operation_date']
            master_internal_id = op.get('internal_id', f'TRX-{op_id}')

            # 🌟 AUTO-MATCH CHECK
            matching_check = conn.execute("""
                SELECT id FROM scanned_checks 
                WHERE amount = ? AND status = 'PENDING' 
                LIMIT 1
            """, (amt,)).fetchone()

            if matching_check:
                chk_id = matching_check['id']
                conn.execute("UPDATE scanned_checks SET status = 'MATCHED', internal_id = ? WHERE id = ?", (master_internal_id, chk_id))
                conn.execute("UPDATE bank_operations SET status = 'MATCHED' WHERE id = ?", (op_id,))
                success_checks += 1
                total_money_processed += amt
                continue 

            # =========================================================
            # 🔥 THE DIRECT DB BULLDOZER (NO MORE SILENT ERRORS)
            # =========================================================
            stock_rows = conn.execute("""
                SELECT id as stock_id,
                       TRIM(UPPER(name)) as name, 
                       quantity, 
                       price_usd, 
                       cost_mad,
                       batch_id
                FROM stock 
                WHERE quantity > 0.001
                ORDER BY COALESCE(batch_id, 0) ASC, id ASC
            """).fetchall()
            
            available_stock = [dict(row) for row in stock_rows]
            
            total_real_stock_value = sum(s['quantity'] * s['cost_mad'] for s in available_stock)
            
            if amt > total_real_stock_value:
                if abs(amt - total_real_stock_value) < 10.0:
                    amt = total_real_stock_value
                else:
                    failed_entries.append(f"{desc} (Bank Check: {amt} DH, Godown Only Has: {round(total_real_stock_value, 2)} DH)")
                    continue

            remaining_to_fulfill = amt
            op_splits = []
            current_chunk_items = []
            current_chunk_total = 0.0
            CHUNK_LIMIT = 19500.0

            for s in available_stock:
                if remaining_to_fulfill <= 0.01:
                    break
                
                item_val = s['cost_mad']
                if item_val <= 0: continue
                
                max_value = s['quantity'] * item_val
                
                if max_value <= remaining_to_fulfill:
                    take_qty = s['quantity']
                else:
                    take_qty = remaining_to_fulfill / item_val
                
                item_qty_left = take_qty
                while item_qty_left > 0.0001:
                    space_in_chunk = CHUNK_LIMIT - current_chunk_total
                    if space_in_chunk <= 0.01:
                        op_splits.append({'amount': current_chunk_total, 'items': current_chunk_items, 'final_ttc': current_chunk_total})
                        current_chunk_items = []
                        current_chunk_total = 0.0
                        space_in_chunk = CHUNK_LIMIT
                    
                    value_of_left = item_qty_left * item_val
                    
                    if value_of_left <= space_in_chunk:
                        current_chunk_items.append({'stock_id': s['stock_id'], 'name': s['name'], 'qty': item_qty_left, 'price_ttc': item_val, 'price_usd': s['price_usd']})
                        current_chunk_total += value_of_left
                        item_qty_left = 0
                    else:
                        qty_to_fit = space_in_chunk / item_val
                        current_chunk_items.append({'stock_id': s['stock_id'], 'name': s['name'], 'qty': qty_to_fit, 'price_ttc': item_val, 'price_usd': s['price_usd']})
                        current_chunk_total += space_in_chunk
                        item_qty_left -= qty_to_fit
                
                remaining_to_fulfill -= (take_qty * item_val)
            
            if current_chunk_items:
                op_splits.append({'amount': current_chunk_total, 'items': current_chunk_items, 'final_ttc': current_chunk_total})

            if remaining_to_fulfill > 0.5:
                failed_entries.append(f"{desc} (Ran out of stock midway! Short by {round(remaining_to_fulfill, 2)} DH)")
                continue

            # =========================================================
            # 🌟 Save Invoices & DIRECTLY Deduct Real Stock
            # =========================================================
            for index, split in enumerate(op_splits):
                year_month = date[:7].replace('-', '/')
                prefix = f"FA {year_month}"
                
                if prefix not in invoice_counters:
                    last_inv = conn.execute("SELECT invoice_number FROM invoices WHERE invoice_number LIKE ? ORDER BY id DESC LIMIT 1", (f"{prefix}-%",)).fetchone()
                    invoice_counters[prefix] = int(last_inv['invoice_number'].split('-')[-1]) if last_inv else 0
                
                invoice_counters[prefix] += 1
                inv_no = f"{prefix}-{str(invoice_counters[prefix]).zfill(3)}"
                
                conn.execute("""
                    INSERT INTO invoices (invoice_number, client_name, total_ttc, created_date, status, 
                                        bank_operation_id, part_no, total_parts, internal_id) 
                    VALUES (?, ?, ?, ?, 'PAID', ?, ?, ?, ?)
                """, (inv_no, desc, split['final_ttc'], date, op_id, index+1, len(op_splits), master_internal_id))

                for item in split['items']:
                    conn.execute('''INSERT INTO sales (transaction_id, item_id, item_name, quantity_sold, cost_mad, price_usd, sale_date) 
                                    VALUES (?, ?, ?, ?, ?, ?, datetime('now'))''', 
                                 (inv_no, item['stock_id'], item['name'], item['qty'], item['price_ttc'], item['price_usd']))
                    
                    conn.execute('UPDATE stock SET quantity = quantity - ? WHERE id = ?', (item['qty'], item['stock_id']))

            conn.execute("UPDATE bank_operations SET status = 'MATCHED' WHERE id = ?", (op_id,))
            conn.execute("DELETE FROM stock WHERE quantity <= 0.001")
            success_count += 1
            total_money_processed += amt
            
        conn.commit()
        
        if success_count > 0 or success_checks > 0:
            flash(f"Success! Processed {round(total_money_processed, 2)} DH. Made {success_count} Invoices.", "success")
        if failed_entries:
            flash(f"System Blocked: {', '.join(failed_entries[:2])}", "danger")

        return redirect(url_for('dashboard'))

    except Exception as e:
        if conn: conn.rollback()
        print(f"CRITICAL BULK ERROR: {e}")
        flash(f"System Error: {str(e)}", "danger")
        return redirect(url_for('reconciliation'))

    finally:
        if conn: conn.close()


if __name__ == '__main__':
        app.run(debug=True, port=5000)