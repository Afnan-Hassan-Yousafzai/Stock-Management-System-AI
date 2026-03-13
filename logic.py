import random
import io
from difflib import SequenceMatcher
from datetime import datetime

# ==========================================
# Section 1: Fuzzy Matching Logic
# ==========================================
def calculate_confidence(invoice_name, bank_desc):
    """Normalizes and compares names for fuzzy matching."""
    if not invoice_name or not bank_desc:
        return 0
    
    inv_n = invoice_name.lower().strip()
    bnk_d = bank_desc.lower().strip()

    similarity = SequenceMatcher(None, inv_n, bnk_d).ratio()
    
    # High-confidence heuristic for containment
    if inv_n in bnk_d or bnk_d in inv_n:
        return 99 
    
    return round(similarity * 100, 2)

# ==========================================
# Section 2: Landed Cost Calculations
# ==========================================
def calculate_article_cost(price_usd, exchange_rate, total_fob, a_freight, b_logistics, c_douane):
    """Calculates unit landed cost in MAD including 5% margin."""
    base_price_mad = price_usd * exchange_rate
    total_extras = a_freight + b_logistics + c_douane
    
    # Proportional allocation by FOB weight
    proportional_share = (price_usd / total_fob) * total_extras
    cost_in_mad = base_price_mad + proportional_share
    
    return round(cost_in_mad * 1.05, 2)

def calculate_landed_costs(articles, exchange_rate, freight_a, logistics_b, douane_c):
    """Batch calculation for factory invoice articles."""
    total_fob = sum(float(item['price']) * float(item['qty']) for item in articles)
    total_extras = float(freight_a) + float(logistics_b) + float(douane_c)
    calculated_items = []

    for item in articles:
        price_usd = float(item['price'])
        qty = float(item['qty'])
        
        base_cost_mad = (price_usd * exchange_rate) * 1.05
        item_total_usd = price_usd * qty
        weight_in_invoice = item_total_usd / total_fob
        extra_cost_share = (weight_in_invoice * total_extras) / qty 
        
        final_unit_cost = base_cost_mad + extra_cost_share
        
        calculated_items.append({
            'name': item['name'],
            'qty': qty,
            'price_usd': price_usd,
            'final_cost_mad': round(final_unit_cost, 2),
            'total_value_mad': round(final_unit_cost * qty, 2)
        })
        
    return calculated_items

# ==========================================
# Section 3: Invoice & Stock Liquidation Logic
# ==========================================

def split_amount_for_invoices(total_amount):
    """Splits high amounts into legal invoice chunks (Max 20,000 DH)."""
    MAX_LIMIT = 20000.0
    SAFE_CHUNK = 19500.0 
    
    if total_amount <= MAX_LIMIT:
        return [total_amount]
    
    chunks = []
    remaining = total_amount
    while remaining > MAX_LIMIT:
        chunks.append(SAFE_CHUNK)
        remaining -= SAFE_CHUNK
    
    if remaining > 0:
        chunks.append(round(remaining, 2))
    return chunks

def pick_stock_for_amount(target_ttc, available_stock):
    import random
    """
    Client Requirement: 
    1. Target HT = TTC / 1.20
    2. FIFO Priority (Oldest batches first)
    3. Random Item & Quantity selection
    4. Tolerance: ±1 to 5 DH
    """
    target_ht = target_ttc / 1.20
    tolerance = 5.0
    
    stock_pool = []
    total_stock_ht = 0.0

    # 🔥 FIX: sqlite3.Row ko pehle normal dictionary mein convert karein
    for row in available_stock:
        item = dict(row) 
        if item['quantity'] > 0:
            item_ht = item['cost_mad'] / 1.20  
            total_stock_ht += (item['quantity'] * item_ht)
            stock_pool.append({
                'name': item.get('name', item.get('item_name')), 
                'quantity': item['quantity'],
                'price_ttc': item['cost_mad'], 
                'price_ht': item_ht,           
                'created_at': item.get('created_at', '')
            })

    # 1. Block if total stock value is insufficient
    if total_stock_ht < target_ht:
        return [], 0.0 

    # 2. Sort by FIFO (Older batches first)
    stock_pool.sort(key=lambda x: str(x['created_at']))
    
    current_ht = 0.0
    selected_items_dict = {}
    max_attempts = 5000 
    attempts = 0
    
    # 3. Main Loop: Random selection with FIFO preference
    while current_ht < (target_ht - tolerance) and attempts < max_attempts:
        attempts += 1
        remaining_ht = target_ht - current_ht
        
        valid_items = [item for item in stock_pool if item['price_ht'] <= (remaining_ht + tolerance) and item['quantity'] > 0]
        
        if not valid_items:
            break 
            
        # Preference to FIFO: Take from the first 10 oldest items
        pool_size = min(len(valid_items), 10)
        picked_item = random.choice(valid_items[:pool_size]) 
        
        max_qty_possible = int((remaining_ht + tolerance) // picked_item['price_ht'])
        actual_max = min(max_qty_possible, int(picked_item['quantity']))
        
        if actual_max <= 0:
            continue
            
        # Pick a random quantity within limits
        qty_to_take = random.randint(1, actual_max)
        item_total_ht = qty_to_take * picked_item['price_ht']
        
        current_ht += item_total_ht
        picked_item['quantity'] -= qty_to_take 
        
        name = picked_item['name']
        # 🔥 FIX: Ab items Name aur Price dono se group honge!
        item_key = f"{name}_{picked_item['price_ttc']}"
        
        if item_key in selected_items_dict:
            selected_items_dict[item_key]['qty'] += qty_to_take
            selected_items_dict[item_key]['total_ht'] += item_total_ht
        else:
            selected_items_dict[item_key] = {
                'name': name,
                'qty': int(qty_to_take),
                'price_ht': picked_item['price_ht'],
                'price_ttc': picked_item['price_ttc'],
                'total_ht': item_total_ht
            }

    # 4. The "Greedy Filler" (Agar thora sa gap reh gaya ho toh usey zabardasti fill karo)
    if abs(target_ht - current_ht) > tolerance:
        remaining_ht = target_ht - current_ht
        for item in stock_pool:
            if remaining_ht <= tolerance: 
                break
            if item['quantity'] > 0 and item['price_ht'] <= (remaining_ht + tolerance):
                max_q = int((remaining_ht + tolerance) // item['price_ht'])
                take_q = min(max_q, int(item['quantity']))
                if take_q > 0:
                    add_ht = take_q * item['price_ht']
                    current_ht += add_ht
                    item['quantity'] -= take_q
                    remaining_ht -= add_ht
                    
                    name = item['name']
                    # 🔥 FIX: Greedy Filler mein bhi Name + Price se grouping
                    item_key = f"{name}_{item['price_ttc']}"
                    
                    if item_key in selected_items_dict:
                        selected_items_dict[item_key]['qty'] += take_q
                        selected_items_dict[item_key]['total_ht'] += add_ht
                    else:
                        selected_items_dict[item_key] = {
                            'name': name,
                            'qty': int(take_q),
                            'price_ht': item['price_ht'],
                            'price_ttc': item['price_ttc'],
                            'total_ht': add_ht
                        }

    # Final Security Check
    if abs(target_ht - current_ht) > tolerance:
        # Stock match completely failed
        return [], 0.0

    final_selection = list(selected_items_dict.values())
    
    # Calculate exact TTC from the perfectly matched HT sum
    final_ttc = round(current_ht * 1.20, 2)
    
    return final_selection, final_ttc

# ==========================================
# Section 4: Bank & Check Matching
# ==========================================

def find_best_match(bank_op, check_docs):
    """
    Rule: Match check document to bank entry using:
    - Same Date
    - Same Amount (±0.5 tolerance)
    - Same Name (Fuzzy confidence > 80)
    """
    matches = []
    for doc in check_docs:
        # 1. Amount Match
        amount_match = abs(float(doc.get('amount', 0)) - float(bank_op.get('amount', 0))) < 0.5
        
        # 2. Date Match
        date_match = doc.get('date') == bank_op.get('date')
        
        # 3. Name Match
        name_score = calculate_confidence(doc.get('name', ''), bank_op.get('description', ''))
        
        if amount_match and date_match and name_score > 80:
            matches.append({
                'check': doc,
                'confidence': name_score,
                'type': doc.get('document_type', 'CHECK')
            })

    return matches