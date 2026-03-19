import os
import io
import json
import base64
import anthropic
from PIL import Image
from pdf2image import convert_from_path

# ==========================================
# AI ENGINE SETUP (CLAUDE SONNET)
# ==========================================
# Place Anthropic API key here (prefer environment variable in production deployments).
ANTHROPIC_API_KEY = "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" 

def get_pages_as_base64(file_path):
    print(f"\n[FILE LOADER] Processing Multi-page: {file_path}")
    base64_list = []
    try:
        if file_path.lower().endswith('.pdf'):
            POPPLER_PATH = os.path.join(os.getcwd(), 'poppler', 'bin')
            pages = convert_from_path(file_path, 150, poppler_path=POPPLER_PATH)
            for i, page in enumerate(pages):
                buffered = io.BytesIO()
                page.save(buffered, format="JPEG", quality=85)
                base64_list.append(base64.b64encode(buffered.getvalue()).decode('utf-8'))
        else:
            img = Image.open(file_path)
            if img.mode in ("RGBA", "P"): img = img.convert("RGB")
            buffered = io.BytesIO()
            img.save(buffered, format="JPEG", quality=85)
            base64_list.append(base64.b64encode(buffered.getvalue()).decode('utf-8'))
        return base64_list
    except Exception as e:
        print(f"[❌ ERROR] Image conversion failed: {e}")
        return []

def call_claude_ai_multi(base64_images, prompt):
    import re  # 🔥 Ye naya import zaroori hai JSON filter karne ke liye
    if not ANTHROPIC_API_KEY: return None
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    content_list = []
    for b64 in base64_images:
        content_list.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
    content_list.append({"type": "text", "text": prompt})

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6", # Aapka apna model
            max_tokens=4096,
            temperature=0,
            system="You are a financial auditor proficient in English and French. Extract data and return ONE unified JSON object. No conversational text.",
            messages=[{"role": "user", "content": content_list}]
        )
        raw_text = response.content[0].text.strip()
        
        # Aapka purana Markdown cleanup logic (safe rakha hai)
        if raw_text.startswith("```"):
            raw_text = raw_text.replace("```json", "").replace("```", "").strip()
            
        # 🔥 THE BULLETPROOF FIX: Sirf Brackets { } ya [ ] ke andar ka text uthao
        match = re.search(r'\{.*\}|\[.*\]', raw_text, re.DOTALL)
        if match:
            clean_json = match.group(0)
        else:
            clean_json = raw_text

        return json.loads(clean_json)
        
    except Exception as e:
        print(f"[❌ AI ERROR] API Call failed: {e}")
        # Debugging ke liye: Agar error aaye toh terminal mein dikhaye AI ne asal mein likha kya tha
        try:
            print(f"[🔍 RAW AI OUTPUT] \n{raw_text}")
        except:
            pass
        return None
# ==========================================
# Section 1: ABC Costs / Financials
# ==========================================
def extract_financials(file_path):
    pages_b64 = get_pages_as_base64(file_path)
    if not pages_b64: return "OTHER", 0.0, "", "UNKNOWN", 0.0 # Return 5 values now

    # Bilingual multi-category prompt optimized for cost-type classification and amount extraction.
    prompt = """
    Analyze this financial document and identify the specific cost category.
    
    1. CATEGORY IDENTIFICATION:
       - If you see 'Freight', 'Fret', 'Shipping', or 'Transport' -> Category: FREIGHT
       - If you see 'Douane', 'Customs', 'Droits', or 'Tax' -> Category: CUSTOMS
       - If you see 'Logistics', 'Transit', 'Handling', or 'Service' -> Category: LOGISTICS
       - Otherwise -> Category: OTHER

    2. VALUE EXTRACTION (STRICT RULES):
       - If Category is FREIGHT: Extract ONLY the 'FREIGHT' line. DO NOT pick 'CFR' or 'TOTAL'.
       - If Category is CUSTOMS: Extract the 'Total à payer' or 'Droit de Douane'.
       - For others: Extract the 'Net à payer' or 'Total TTC'.
       - Format amount as float, date as YYYY-MM-DD.

    3. EXCHANGE RATE EXTRACTION (STRICT RULE FOR DUM/GOV DOCS):
       - Look for 'Taux de change', 'Exchange Rate', or 'Taux' (usually USD to MAD).
       - Extract as a decimal float (e.g., 10.15, 9.85). If not found, return 0.0.

    Return EXACTLY this JSON:
    {
        "category": "FREIGHT/CUSTOMS/LOGISTICS/OTHER",
        "found_amount": 0.0,
        "formatted_date": "YYYY-MM-DD",
        "extracted_name": "Entity Name",
        "exchange_rate": 0.0
    }
    """
    
    result = call_claude_ai_multi(pages_b64, prompt)
    
    # 🔥 Safety Check: Agar AI overload ki wajah se None bhej de
    if result is None:
        print("[❌ AI ERROR] Server overloaded. Could not process financial document.")
        return "OTHER", 0.0, "", "UNKNOWN", 0.0

    if result:
        # Read normalized fields with safe defaults when keys are missing.
        category = result.get("category", "OTHER")
        amount = float(result.get("found_amount", 0.0))
        date = result.get("formatted_date", "")
        name = result.get("extracted_name", "Unknown Entity")
        
        # Naya Exchange Rate Field
        exchange_rate = float(result.get("exchange_rate", 0.0))
        
        print(f"[AI DETECTED] {category} | Amount: {amount} | From: {name} | Ex. Rate: {exchange_rate}")
        return category, amount, date, name, exchange_rate
    
    return "OTHER", 0.0, "", "UNKNOWN", 0.0
# ==========================================
# Section 2: Factory Invoice (D.U.M) - Multi-page extraction
# ==========================================
def get_items_from_image(file_path):
    pages_b64 = get_pages_as_base64(file_path)
    if not pages_b64: return {'items': [], 'accuracy': 0}, 0

    prompt = """
Analyze this document as a Senior Forensic Auditor. Your mission is 100% data integrity and mathematical reconciliation. 

1. LANGUAGE & CURRENCY DETECTION:
   - Identify if labels are in English or French (e.g., VAT = TVA, Freight = Fret, Customs = Douane).
   - Detect primary currency (USD/MAD). If symbols ($ or DH) differ, note the primary document currency.

2. ITEMS EXTRACTION:
   - Extract ALL line items. Keys: "n" (name), "q" (qty), "p" (unit price), "t" (line total).

3. AGGRESSIVE COST & TAX HUNTING (Search below the main table and in the Summary/Footer section):
   - 'freight': Look for 'Freight', 'Fret', 'Transport', 'CFR', 'Shipping'.
   - 'customs': Look for 'Douane', 'Customs', 'Droits de Douane', 'Taxe Import'.
   - 'logistics': Look for 'Logistics', 'Transit', 'Handling', 'Service Charge'.
   - 'tva': Look specifically for 'TVA', 'VAT', 'T.V.A 20%', 'T.V.A 10%', 'T.V.A 7%'. (Expect: 540.00 in current doc)
   - 'other_fees': Look for 'Taxe Regional', 'Stamp Duty', 'Timbre', 'Parafiscale', 'Insurance', 'Assurance'. (Expect: 81.00 in current doc)

4. MATHEMATICAL RECONCILIATION (STRICT AUDIT RULE):
   - Step A: Calculate 'fob_total' = Sum of all item "t" values.
   - Step B: Calculate 'total_costs' = sum(freight, customs, logistics, tva, other_fees).
   - Step C: Check if (fob_total + total_costs) equals the 'Grand Total' printed on the document.
   - If there is any discrepancy, RE-SCAN the document for any missing numbers or handwritten notes.

Return ONLY this JSON structure:
{
  "currency": "USD/MAD",
  "items": [{"n": "Name", "q": 0.0, "p": 0.0, "t": 0.0}],
  "fob_total": 0.0,
  "costs": {
      "freight": 0.0,
      "customs": 0.0,
      "logistics": 0.0,
      "tva": 0.0,
      "other_fees": 0.0
  },
  "grand_total": 0.0,
  "confidence": 100
}
"""
    
    # AI API Call
    result = call_claude_ai_multi(pages_b64, prompt)
    
    # 🔥 THE BULLETPROOF FIX: Check if AI returned None (Overloaded)
    if result is None:
        print("[❌ AI ERROR] AI Engine is overloaded or returned None. Aborting safely.")
        return None, 0

    # Initialize final_data safely now that we know 'result' exists
    final_data = {
        'items': [],
        'currency': result.get('currency', 'USD'),
        'freight': float(result.get('costs', {}).get('freight', 0)),
        'customs': float(result.get('costs', {}).get('customs', 0)),
        'logistics': float(result.get('costs', {}).get('logistics', 0)),
        'tva': float(result.get('costs', {}).get('tva', 0)),
        'other_taxes': float(result.get('costs', {}).get('other_fees', 0)),
        'total_ttc_ai': float(result.get('grand_total', 0))
    }
    
    final_accuracy = 0

    try:
        # 1. Items extract aur map karein
        items = []
        for item in result.get('items', []):
            items.append({
                'name': item.get('n', item.get('name', 'Unknown')),
                'qty': float(item.get('q', item.get('qty', 0))),
                'price': float(item.get('p', item.get('price', 0))),
                'total': float(item.get('t', item.get('total', 0)))
            })
        final_data['items'] = items
        
        # 2. Saare "Audit Fields" double check
        costs = result.get('costs', {})
        final_data['freight'] = float(costs.get('freight', 0))
        final_data['customs'] = float(costs.get('customs', 0))
        final_data['logistics'] = float(costs.get('logistics', 0))
        final_data['tva'] = float(costs.get('tva', 0))
        final_data['other_taxes'] = float(costs.get('other_fees', 0)) 
        
        final_data['total_ttc_ai'] = float(result.get('grand_total', 0))

        # 3. 🔥 THE 100% MATHEMATICAL RECONCILIATION
        sum_items = sum(i['total'] for i in items)
        
        # Formula: Items + Freight + Customs + Logistics + TVA + Regional Taxes
        calculated_total = (
            sum_items + 
            final_data['freight'] + 
            final_data['customs'] + 
            final_data['logistics'] + 
            final_data['tva'] + 
            final_data['other_taxes']
        )
        
        if items:
            # Check A: Row-by-Row accuracy (Qty * Price == Total)
            line_math_ok = all(abs((i['qty'] * i['price']) - i['total']) < 0.1 for i in items)
            
            # Check B: Global accuracy (Calculated Sum == Document Grand Total)
            # 0.5 tolerance for rounding
            total_reconciled = abs(calculated_total - final_data['total_ttc_ai']) < 0.5
            
            if line_math_ok and total_reconciled:
                final_accuracy = 100
                print(f"[✅ AUDIT PASSED] Math matches document exactly.")
            else:
                # Math mismatch alert
                final_accuracy = min(result.get("confidence", 85), 85)
                diff = abs(calculated_total - final_data['total_ttc_ai'])
                print(f"[⚠️ AUDIT WARNING] Math Mismatch! Difference: {round(diff, 2)}")

    except Exception as e:
        print(f"[❌ CRITICAL ERROR] Data parsing logic failed: {e}")
        final_accuracy = 50 

    return final_data, final_accuracy 

# ==========================================
# Section 3: Bank Operations Extraction (Updated for Attijariwafa/Moroccan Banks)
# ==========================================
def extract_bank_operations(file_path):
    pages_b64 = get_pages_as_base64(file_path)
    if not pages_b64: return []

    # 🔥 DEDICATED PROMPT: Focused strictly on Table Rows & Mathematical merging
    prompt = """
    Analyze this Moroccan bank statement (Attijariwafa). 
    Extract ALL incoming funds (CREDIT column) from the transaction tables.

    STRICT NUMBER MERGING:
    Amounts in Attijariwafa PDFs are often split (e.g., thousands on one line, decimals on another). 
    You MUST merge them: "300" + "000,00" = 300000.00.

    CLEANING RULES:
    - "original_description": Extract the EXACT raw text line as it appears in the PDF (e.g., "VIREMENT RECU DE MR YAAGOUBI", "REMISE CHEQUE A ENC 43111786").
    - "description": Remove "VIR.WEB RECU DE", "VIREMENT RECU DE", "VERSEMENT ESPECE", "REMISE CHEQUE". If a name is present (e.g. "YAAGOUBI"), return ONLY "YAAGOUBI". If only a number is present, return that number.

    Return ONLY this JSON structure:
    {
        "transactions": [
            {
                "date": "YYYY-MM-DD", 
                "description": "CLEAN NAME", 
                "original_description": "FULL RAW TEXT FROM BANK",
                "amount": 0.0, 
                "type": "CHECK/TRANSFER/DEPOSIT"
            }
        ]
    }
    """
    
    import json
    # API Call
    result = call_claude_ai_multi(pages_b64, prompt)
    
    # 🔥 FIX 1: AI Overload Safety
    if result is None:
        print("[❌ AI ERROR] Server overloaded. Could not process statement.")
        return None 

    try:
        # 🔥 FIX 2: Handle both Dictionary and Direct List responses
        if isinstance(result, dict) and "transactions" in result:
            transactions = result["transactions"]
        elif isinstance(result, list):
            transactions = result
        else:
            print("[❌ FORMAT ERROR] AI returned unexpected format.")
            return []

        print(f"[✅ SUCCESS] Extracted {len(transactions)} bank operations.")
        return transactions

    except Exception as e:
        print(f"[❌ PARSING ERROR]: {e}")
        return []
# ==========================================
# Section 4: Individual Check/Draft Extraction (New for Matching)
# ==========================================
def extract_check_details(file_path):
    """Specific function to read uploaded Check or Lettre Cheque images for matching."""
    pages_b64 = get_pages_as_base64(file_path)
    if not pages_b64: return None

    prompt = """
    Analyze this Check or Lettre de Change (Bank Draft) image.
    Extract the core details required for bank statement matching.

    1. NAME: The name of the person or company who wrote the check.
    2. DATE: The date written on the check (YYYY-MM-DD).
    3. AMOUNT: The numeric amount written on the check.

    Return ONLY this JSON:
    {
        "name": "Full Name",
        "date": "YYYY-MM-DD",
        "amount": 0.0,
        "document_type": "CHECK/DRAFT"
    }
    """
    
    result = call_claude_ai_multi(pages_b64, prompt)
    return result

def scan_single_check(file_path):
    import json
    
    print(f"Scanning check from: {file_path}")
    
    # 🔥 FIX: Direct file read karne ke bajaye, apna converter use kiya 
    # (Ye automatically har PNG/PDF ko JPEG bna kar Claude ko dega)
    pages_b64 = get_pages_as_base64(file_path)
    if not pages_b64:
        print("[❌ FILE READ ERROR] Could not read or convert image.")
        return None
        
    prompt = """
    Analyze this image of a bank check, Lettre Cheque, or LCN.
    Extract the following information:
    1. 'name': The name of the payer (Client Name or Company). Remove titles like MR, MME, SA, SARL.
    2. 'amount': The exact numerical amount in DH (Float format, e.g., 15000.00).
    3. 'date': The date written on the check (Format: YYYY-MM-DD). If no date is found, use today's date.
    4. 'check_number': The check reference number (usually at the bottom). If not found, return "N/A".

    Return ONLY a valid JSON object in this exact structure, with NO extra text:
    {
        "name": "CLEAN CLIENT NAME",
        "amount": 15000.00,
        "date": "2025-05-15",
        "check_number": "12345678"
    }
    """
    
    try:
        # Pura pages_b64 list bhej rahe hain
        result = call_claude_ai_multi(pages_b64, prompt)
        
        # JSON parsing
        if isinstance(result, str):
            clean_json = result.replace("```json", "").replace("```", "").strip()
            data = json.loads(clean_json)
        elif isinstance(result, dict):
            data = result
        else:
            print("[❌ AI FORMAT ERROR] Unknown format returned by AI")
            return None
            
        print(f"[✅ CHECK SCANNED SUCCESSFULLY] Name: {data.get('name')}, Amount: {data.get('amount')}")
        return data

    except Exception as e:
        print(f"[❌ AI CHECK SCAN ERROR] Check Terminal: {e}")
        return None