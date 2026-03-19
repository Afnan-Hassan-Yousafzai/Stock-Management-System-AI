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
# Section 2: Landed Cost Calculations (True Cost Accounting Fix)
# ==========================================
def calculate_article_cost(price_usd, gov_doc_exchange_rate, total_pure_articles_usd, total_abc_mad):
    """Calculates single unit landed cost perfectly using ABC Accounting."""
    if total_pure_articles_usd <= 0: return 0

    # 1. True base cost in MAD (Using exact Gov Doc Rate)
    base_price_mad = price_usd * gov_doc_exchange_rate
    
    # 2. Item's weight percentage in the whole container (Pure USD basis)
    weight_percentage = price_usd / total_pure_articles_usd 
    
    # 3. Proportional ABC share per unit
    unit_abc_share = weight_percentage * total_abc_mad
    
    # 4. Final True Cost (+ 5% margin if required by business logic)
    true_cost_mad = base_price_mad + unit_abc_share
    
    return round(true_cost_mad * 1.05, 2)

def calculate_landed_costs(articles, gov_doc_exchange_rate, freight_a, logistics_b, douane_c):
    """
    Batch calculation for factory invoice articles.
    🚨 THIS MUST ONLY BE CALLED WHEN GOV DOC IS UPLOADED (To get true Exchange Rate & ABC)
    """
    # STEP 1: Calculate "Pure Sum of Articles" (No Manufacturer Freight/Grand Total)
    total_pure_articles_usd = sum(float(item['price']) * float(item['qty']) for item in articles)
    
    # Total ABC (Activity Based Costing) in MAD
    total_abc_mad = float(freight_a) + float(logistics_b) + float(douane_c)
    
    calculated_items = []

    for item in articles:
        price_usd = float(item['price'])
        qty = float(item['qty'])
        
        if qty <= 0: continue

        # STEP 2: True Base Cost in MAD
        base_cost_mad = price_usd * float(gov_doc_exchange_rate)
        
        # STEP 3: Proportional ABC Distribution (Strictly based on pure article value)
        item_total_usd = price_usd * qty
        weight_in_invoice = item_total_usd / total_pure_articles_usd if total_pure_articles_usd > 0 else 0
        
        total_abc_for_this_item = weight_in_invoice * total_abc_mad
        unit_abc_share = total_abc_for_this_item / qty 
        
        # STEP 4: Final Unit Cost
        final_unit_cost = base_cost_mad + unit_abc_share
        
        # Applying 5% margin (Retained from original logic)
        final_unit_cost_with_margin = final_unit_cost * 1.05
        
        calculated_items.append({
            'name': item['name'],
            'qty': qty,
            'price_usd': price_usd,
            'final_cost_mad': round(final_unit_cost_with_margin, 2),
            'total_value_mad': round(final_unit_cost_with_margin * qty, 2)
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