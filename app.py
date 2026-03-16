from flask import Flask, flash, jsonify, render_template, request, redirect, url_for, session # Session is imported here because it is used across authentication and cost-capture workflows.
import os
from logic import calculate_confidence, split_amount_for_invoices, pick_stock_for_amount
import database
from datetime import datetime
from ai_engine import get_items_from_image
import ai_engine
import sqlite3
import json
import time 
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import timedelta
from flask import session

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
                           total_revenue=total_revenue)


@app.route('/view_combined_invoice/<invoice_no>')
@login_required
def view_combined_invoice(invoice_no):
    """Merge all split-part invoices that share the same Bank Operation ID into a single consolidated view."""
    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Pehle is invoice ki basic details aur bank link nikalain
        current_inv = conn.execute("""
            SELECT bank_operation_id, total_parts, client_name, created_date 
            FROM invoices WHERE invoice_number = ?
        """, (invoice_no,)).fetchone()
        
        if not current_inv:
            conn.close()
            return f"Error: Invoice {invoice_no} not found.", 404

        # 🔥 FIX 1: Agar bank_operation_id missing hai (Manual Sale), toh combine nahi ho sakta
        bank_op_id = current_inv['bank_operation_id']
        
        if not bank_op_id:
            # Standalone invoice hai, seedha normal view par bhej do
            conn.close()
            return redirect(url_for('view_invoice', inv_no=invoice_no))

        # 2) Is Bank ID se juri saari invoices (parts) uthao
        all_parts = conn.execute("""
            SELECT invoice_number, total_ttc FROM invoices 
            WHERE bank_operation_id = ? ORDER BY part_no ASC
        """, (bank_op_id,)).fetchall()
        
        # 🔥 FIX 2: Safety Check taake dashboard crash na ho
        if not all_parts:
            conn.close()
            return "Error: No parts found for this transaction link.", 404

        # 3) In sab invoices ke saare items sales table se ikhatta karein
        combined_items_raw = []
        total_ttc_combined = 0
        
        for part in all_parts:
            total_ttc_combined += part['total_ttc']
            items = conn.execute("""
                SELECT item_name, quantity_sold, cost_mad 
                FROM sales WHERE transaction_id = ?
            """, (part['invoice_number'],)).fetchall()
            combined_items_raw.extend(items)

        # 4) Items ko Group karein (Naam + Price matching)
        item_map = {}
        for row in combined_items_raw:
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

        # Template ke liye list taiyar karein
        formatted_items = []
        for data in item_map.values():
            formatted_items.append({
                'item_name': data['name'],
                'quantity_sold': data['qty'],
                'cost_mad': data['price_ht'], 
                'total_mad': data['total_ht']
            })

        # Final Financials (HT aur TVA recalculate karein)
        ht_combined = total_ttc_combined / 1.20
        tva_combined = total_ttc_combined - ht_combined

        batch = {
            'ref_number': f"COMBINED-{invoice_no}",
            'client_name': current_inv['client_name'],
            'items': formatted_items,
            'total_ht': round(ht_combined, 2),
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
    
@app.route('/delete_invoice/<inv_no>', methods=['POST'])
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
            for op in transactions:
                # Ensure description is cleaned and capitalized
                clean_desc = str(op.get('description', 'UNKNOWN')).upper()
                
                conn.execute('''
                    INSERT INTO bank_operations (operation_date, amount, description, type, status) 
                    VALUES (?, ?, ?, ?, 'UNMATCHED')
                ''', (op['date'], op['amount'], clean_desc, op['type']))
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
    conn = None # Initialize variable for safety
    try:
        amt = float(request.form.get('amount', 0))
        date = request.form.get('date')
        desc = request.form.get('description', 'BANK ENTRY').upper()
        
        # 🔥 THE NEW FEATURE: User ne UI se jo Check select kiya uski ID
        check_id = request.form.get('check_id') 

        # ==========================================
        # STEP 1: FIND MATCHING SCANNED CHECK
        # ==========================================
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        matched_check_info = None
        
        if check_id:
            # 🟢 SCENARIO A: User ne exact check select kar liya (100% Accuracy)
            chk = conn.execute("SELECT * FROM scanned_checks WHERE id = ?", (check_id,)).fetchone()
            if chk:
                matched_check_info = dict(chk)
        else:
            # 🔵 SCENARIO B: Fallback / Old Logic (Agar Direct Virement hai ya ID nahi aayi)
            check_query = "SELECT * FROM scanned_checks WHERE status = 'PENDING' AND amount = ?"
            matching_checks = conn.execute(check_query, (amt,)).fetchall()
            
            if len(matching_checks) == 1:
                matched_check_info = dict(matching_checks[0])
            elif len(matching_checks) > 1:
                for c in matching_checks:
                    if c['client_name'].upper() in desc or desc in c['client_name'].upper():
                        matched_check_info = dict(c)
                        break
        
        # Fauran connection band karein taake lock na ho
        conn.close()
        conn = None

        # ==========================================
        # STEP 2: STOCK LIQUIDATION & SPLITTING
        # ==========================================
        available_stock = database.get_consolidated_stock() 
        chunks = split_amount_for_invoices(amt)
        
        operation_details = {
            'original_op': {'amount': amt, 'date': date, 'description': desc}, 
            'splits': [],
            'matched_check': matched_check_info 
        }

        for chunk_amt in chunks:
            items, final_ttc = pick_stock_for_amount(chunk_amt, available_stock)
            
            # 🔥 THE BLOCKER RULE: Agar stock khatam hai toh foran rok do!
            if not items:
                flash(f"Error: Insufficient stock to generate an invoice for {chunk_amt} DH! Please add stock first.", "danger")
                return redirect(url_for('reconciliation'))
                
            operation_details['splits'].append({
                'amount': chunk_amt, 
                'items': items, 
                'final_ttc': final_ttc
            })

        # ==========================================
        # STEP 3: RENDER PREVIEW PAGE
        # ==========================================
        return render_template('review_bank.html', actions=[operation_details])
        
    except Exception as e:
        flash(f"Calculation Error: {e}", "danger")
        return redirect(url_for('reconciliation'))
    finally:
        # 🔥 The Ultimate Safety Net: Agar code crash hua toh bhi lock nahi hoga
        if conn:
            conn.close()
# Finalization route: create invoices/sales from reviewed split data and show success output.
import json

@app.route('/finalize_bank_invoices', methods=['POST'])
@login_required
def finalize_bank_invoices():
    try:
        ops_json = request.form.getlist('op_data[]')
        generated_ids = [] 
        
        now = datetime.now()
        month_str = now.strftime("%Y-%m")

        conn_seq = database.get_db_connection()
        conn_seq.row_factory = sqlite3.Row
        last_inv = conn_seq.execute("""
            SELECT invoice_number FROM invoices 
            WHERE invoice_number LIKE ? 
            ORDER BY invoice_number DESC LIMIT 1
        """, (f"FAC-{month_str}-%",)).fetchone()
        conn_seq.close()

        base_count = int(last_inv['invoice_number'].split('-')[-1]) if last_inv else 0
        
        for op_str in ops_json:
            op = json.loads(op_str)
            orig = op['original_op'] 

            # ==========================================
            # 🔥 THE STRICT GUARDRAIL (FIXED SQLITE3.ROW ERROR)
            # ==========================================
            available_stock = database.get_consolidated_stock()
            for split in op['splits']:
                for item in split['items']:
                    
                    # 🔥 FIX: sqlite3.Row ko safely read karne ka tareeqa
                    found_qty = 0
                    for row in available_stock:
                        s = dict(row) # Row ko pehle dictionary banayen
                        s_name = s.get('name', s.get('item_name'))
                        
                        if s_name == item['name'] and s['cost_mad'] == item['price_ttc']:
                            found_qty += s['quantity']
                    
                    if found_qty < item['qty']:
                        # AGAR STOCK KAM HAI TOH FORAN CANCEL KAR DO!
                        error_msg = f"""
                        <div style='padding: 50px; text-align: center; font-family: sans-serif;'>
                            <h2 style='color: #dc2626;'>❌ CRITICAL ERROR</h2>
                            <p style='font-size: 18px;'>Stock unexpectedly unavailable for <b>{item['name']}</b>.</p>
                            <p>Required: <b>{item['qty']}</b>, Found in Godown: <b>{found_qty}</b>.</p>
                            <p style='color: #64748b;'>Process aborted safely. No invoices were generated and Check is NOT matched.</p>
                            <a href='/reconciliation' style='display: inline-block; margin-top: 20px; padding: 10px 20px; background: #0f172a; color: white; text-decoration: none; border-radius: 8px;'>Go Back</a>
                        </div>
                        """
                        return error_msg
            # ==========================================
            
            # STEP 1: Bank Operation ID
            conn1 = database.get_db_connection()
            bank_op = conn1.execute("SELECT id FROM bank_operations WHERE amount = ? AND operation_date = ? AND status = 'UNMATCHED' LIMIT 1", 
                                 (orig['amount'], orig['date'])).fetchone()
            bank_op_id = bank_op['id'] if bank_op else None
            conn1.close()

            # STEP 2: Invoices Banao aur Stock Minus Karo
            for index, split in enumerate(op['splits']):
                
                base_count += 1 
                inv_no = f"FAC-{month_str}-{str(base_count).zfill(3)}"
                
                conn2 = database.get_db_connection()
                conn2.execute("""
                    INSERT INTO invoices (invoice_number, client_name, total_ttc, created_date, status, 
                                        bank_operation_id, part_no, total_parts) 
                    VALUES (?, ?, ?, ?, 'PAID', ?, ?, ?)
                """, (inv_no, orig['description'], split['final_ttc'], orig['date'], bank_op_id, index+1, len(op['splits'])))
                conn2.commit()
                conn2.close()
                
                # Stock Minus
                for item in split['items']:
                    database.record_sale_fifo(item['name'], item['price_ttc'], item['qty'], inv_no)
                
                generated_ids.append(inv_no)
            
            # STEP 3: Bank Operation ko MATCHED mark karo
            if bank_op_id:
                conn3 = database.get_db_connection()
                conn3.execute("UPDATE bank_operations SET status = 'MATCHED' WHERE id = ?", (bank_op_id,))
                conn3.commit()
                conn3.close()
            
            # STEP 4: Scanned Check ko MATCHED mark karo (Agar exist karta hai)
            if 'matched_check' in op and op['matched_check']:
                chk_id = op['matched_check']['id']
                conn4 = database.get_db_connection()
                conn4.execute("UPDATE scanned_checks SET status = 'MATCHED' WHERE id = ?", (chk_id,))
                conn4.commit()
                conn4.close()

        return render_template('sale_success.html', invoices=generated_ids)
        
    except Exception as e:
        print(f"Finalize Error: {e}")
        return f"Error Generating Invoice: {e}"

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
        month_str = now.strftime("%Y-%m")
        last_inv = conn.execute("""
            SELECT invoice_number FROM invoices 
            WHERE invoice_number LIKE ? 
            ORDER BY invoice_number DESC LIMIT 1
        """, (f"FAC-{month_str}-%",)).fetchone()

        base_count = int(last_inv['invoice_number'].split('-')[-1]) if last_inv else 0

        # Create one invoice row per calculated part amount.
        for index, amt in enumerate(invoice_parts):
            part_no = index + 1 
            inv_no = f"FAC-{month_str}-{str(base_count + part_no).zfill(3)}"
            
            conn.execute("""
                INSERT INTO invoices (invoice_number, client_name, total_ttc, created_date, status, part_no, total_parts) 
                VALUES (?, ?, ?, ?, 'UNPAID', ?, ?)
            """, (inv_no, client_name, amt, now.strftime("%Y-%m-%d %H:%M:%S"), part_no, total_parts))
            
            generated_ids.append(inv_no)

        conn.commit()
        conn.close()

        # Record stock movement and link it to the first generated invoice as transaction anchor.
        database.record_sale_fifo(item_name, cost_mad, qty_to_sell, generated_ids[0])
        
        return render_template('sale_success.html', invoices=generated_ids)

    except Exception as e:
        print(f"CRITICAL ERROR: {e}")
        return f"Error: {str(e)}"
@app.route('/upload_page')
@login_required
def index():
        return render_template('index.html')

@app.route('/calculate', methods=['POST'])
@login_required
def calculate():
    try:
        # 1. Inputs uthayen
        f_val = float(request.form.get('freight_a', 0)) # Value (4000)
        f_curr = request.form.get('freight_currency', 'USD') # USD ya MAD
        
        b_mad = float(request.form.get('logistics_b', 0))
        c_mad = float(request.form.get('douane_c', 0))
        ex_rate = float(request.form.get('exchange_rate', 10.5))

        # 2. 🔥 CURRENCY CHECK: Agar USD hai toh convert karo, warna wese hi rehne do
        if f_curr == 'USD':
            freight_mad = f_val * ex_rate
            print(f"💱 Converting Freight: ${f_val} -> {freight_mad} MAD")
        else:
            freight_mad = f_val
            print(f"✅ Freight already in MAD: {freight_mad}")

        total_extra_mad = freight_mad + b_mad + c_mad
        
        # 3. Baqi calculations (Lockstep loop)
        original_names = request.form.getlist('original_names[]')
        confirmed_names = request.form.getlist('item_names[]')
        qtys = [float(q) for q in request.form.getlist('item_qtys[]')]
        prices_usd = [float(p) for p in request.form.getlist('item_prices[]')]
        
        total_fob_usd = sum(q * p for q, p in zip(qtys, prices_usd))
        
        results = []
        for orig, n, q, p_usd in zip(original_names, confirmed_names, qtys, prices_usd):
            # Base Cost (Item price * Rate + 5% Margin)
            base_cost_mad = (p_usd * ex_rate) * 1.05 
            
            # Weight allocation
            weight = (q * p_usd) / total_fob_usd if total_fob_usd > 0 else 0
            
            # Extra costs allocation
            extra_share = (weight * total_extra_mad) / q if q > 0 else 0
            
            final_cost = round(base_cost_mad + extra_share, 2)
            
            results.append({
                'name': n,
                'quantity': q,
                'price_usd': p_usd,
                'cost_mad': final_cost
            })
        
        database.save_stock_batch(results)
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

    file_path = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    file.save(file_path)

    # Flow 1: Factory invoice OCR/extraction and editable review payload.
    if doc_type == 'factory':
        # 1) Start timer to capture AI processing duration.
        import time
        start_time = time.time()
        
        # 2) Extract structured items from uploaded document using AI engine.
        ai_result, accuracy = ai_engine.get_items_from_image(file_path)
        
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
        
        return render_template('edit_data.html', 
                       items=processed_items, 
                       all_products=all_products,
                       freight=ai_result.get('freight', 0.0), 
                       # --- Naye Fields Jo Humne AI Engine mein add kiye ---
                       tva=ai_result.get('tva', 0.0), 
                       other_taxes=ai_result.get('other_taxes', 0.0),
                       total_ttc_ai=ai_result.get('total_ttc_ai', 0.0),
                       # --------------------------------------------------
                       accuracy=accuracy,
                       bank_val=0  
                       )

    # Flow 2: Costs document extraction (freight/customs/logistics).
    elif doc_type == 'costs':
        # Extract normalized category + amount/date/payer instead of raw unstructured text.
        category, amount, date, payer_name = ai_engine.extract_financials(file_path)
        
        # Debug trace for quick verification in terminal.
        print(f"DEBUG: AI identified this as {category}")
        
        # Send inferred category to preselect dropdown in the edit form.
        return render_template('edit_costs.html', 
                               amount=amount, 
                               category=category, 
                               date=date, 
                               payer=payer_name)

    # Flow 3: Bank/check document extraction and edit form prefill.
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
        
        session[category] = amount
        
        conn = database.get_db_connection()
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

@app.route('/delete_sale/<inv_no>')
@login_required
def delete_sale(inv_no):
    try:
        conn = database.get_db_connection()
        conn.row_factory = sqlite3.Row
        
        # 1) Load invoice clicked by user.
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_number = ?", (inv_no,)).fetchone()
        
        if invoice:
            # Fetch all related sales so stock quantities can be restored before deletion.
            sales = conn.execute("""
                SELECT s.* FROM sales s 
                JOIN invoices i ON s.transaction_id = i.invoice_number
                WHERE i.client_name = ? AND i.created_date = ?
            """, (invoice['client_name'], invoice['created_date'])).fetchall()

            # Restore stock quantities from each sold row.
            for s in sales:
                conn.execute("UPDATE stock SET quantity = quantity + ? WHERE name = ?", 
                             (s['quantity_sold'], s['item_name']))
            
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
        
        # 3) Remove bank operations to fully reset reconciliation history.
        conn.execute("DELETE FROM bank_operations")
        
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
  
    if not month:
        return "Error: Mahina (Month) select nahi kiya gaya."

    # Fetch monthly sales from database for report generation.
    sales = database.get_sales_by_month(month, year)
    
    if not sales:
        flash(f"No sales found for the month {month}-{year}.", "warning")
        return redirect(url_for('dashboard'))

    # Build template-ready rows and compute per-line totals.
    formatted_items = []
    total_ttc = 0

    for row in sales:
        qty = row['quantity_sold']
        cost = row['cost_mad']
        line_total = qty * cost
        
        # Convert each DB row into the invoice template item schema.
        formatted_items.append({
            'item_name': row['item_name'],
            'quantity_sold': qty,
            'cost_mad': cost,
            'total_mad': line_total  # Include computed line total for report rendering.
        })
        
        total_ttc += line_total

    # Compute final report totals (HT/TVA/TTC).
    ht = total_ttc / 1.20
    tva = total_ttc - ht
    
    batch = {
        'ref_number': f"REP-{year}-{month}",
        'client_name': f"Rapport Mensuel ({month}/{year})",
        'items': formatted_items,  # Use normalized row structure expected by invoice template.
        'total_ht': round(ht, 2),
        'tva': round(tva, 2),
        'total_ttc': round(total_ttc, 2),
        'date': datetime.now().strftime("%d-%m-%Y"),
        'is_report': True 
    }

    return render_template('invoice_professional.html', batch=batch)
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
    results = [{
        'name': name, 
        'quantity': qty, 
        'price_usd': 0.0, 
        'cost_mad': final_cost_with_margin  # Persist the margin-adjusted MAD cost.
    }]
    
    database.save_stock_batch(results)
    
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

@app.route('/view_invoice/<inv_no>')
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
        amounts = request.form.getlist('amounts[]')
        types = request.form.getlist('types[]')

        conn = database.get_db_connection()
        for d, desc, amt, t in zip(dates, descriptions, amounts, types):
            conn.execute('''
                INSERT INTO bank_operations (operation_date, amount, description, type, status) 
                VALUES (?, ?, ?, ?, 'UNMATCHED')
            ''', (d, amt, desc.upper(), t))
        
        conn.commit()
        conn.close()

        flash(f"Successfully saved {len(dates)} entries!", "success")
        return redirect(url_for('reconciliation')) # Ab seedha reconciliation par jayein match karne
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
        conn.execute('''
            INSERT INTO bank_operations (operation_date, amount, description, type, status) 
            VALUES (?, ?, ?, ?, 'UNMATCHED')
        ''', (date, amt, desc, op_type))
        conn.commit()
        conn.close()
        
        flash("Manual Bank Entry added successfully!", "success")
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
if __name__ == '__main__':
        app.run(debug=True, port=5000)