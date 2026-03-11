def split_sales_into_invoice_groups(sales_items, limit=20000):
    """
    Split sale items into invoice groups.
    If a single item's total quantity exceeds the limit, it splits the QUANTITY across multiple invoices.
    """
    invoice_groups = []
    current_group = []
    current_total = 0

    for sale in sales_items:
        qty_remaining = sale['quantity_sold']
        unit_price = sale['cost_mad']

        while qty_remaining > 0:
            # Check karein ke is bill mein kitni space baki hai
            available_space = limit - current_total

            # Agar ek single unit ki qeemat hi 20k se oopar hai (e.g. 1 Machine = 25,000)
            # Toh majbooran usay ek alag bill mein rakhna parega
            if unit_price > limit:
                if current_group:
                    invoice_groups.append(current_group)
                    current_group = []
                    current_total = 0
                
                # Copy dictionary but update quantity to remaining
                item_copy = sale.copy()
                item_copy['quantity_sold'] = qty_remaining
                invoice_groups.append([item_copy])
                break # Is item ka kaam khatam

            # Is bachi hui space mein hum kitne units daal sakte hain?
            max_qty_to_fit = int(available_space // unit_price)

            # Agar 1 unit ki jagah bhi nahi bachi, toh naya bill shuru karo
            if max_qty_to_fit == 0:
                invoice_groups.append(current_group)
                current_group = []
                current_total = 0
                continue

            # Jitne units is bill mein fit aa sakte hain, utne daal do
            qty_to_add = min(max_qty_to_fit, qty_remaining)

            # Item ki copy bana kar usme nayi (split) quantity dalo
            item_copy = sale.copy()
            item_copy['quantity_sold'] = qty_to_add
            
            current_group.append(item_copy)
            current_total += (qty_to_add * unit_price)

            # Jo units bill mein daal diye, unko total mein se minus kar do
            qty_remaining -= qty_to_add

    # Akhir mein agar koi bill aadha bana hua reh gaya hai toh usay bhi list mein daal do
    if current_group:
        invoice_groups.append(current_group)
        
    return invoice_groups