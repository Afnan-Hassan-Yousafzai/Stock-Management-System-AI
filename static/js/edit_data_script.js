function validateRow(row) {
    let qty = parseFloat(row.querySelector('.qty-input').value) || 0;
    let price = parseFloat(row.querySelector('.price-input').value) || 0;
    let totalInput = row.querySelector('.total-input');
    let currentTotal = parseFloat(totalInput.value) || 0;
    
    // Hidden backend name-resolution status for each row (EXACT, ALIAS, NEW).
    let nameStatus = row.getAttribute('data-name-status'); 

    let expectedTotal = (qty * price);
    let mathMatch = Math.abs(expectedTotal - currentTotal) <= 0.05;

    // Reset row-state classes before applying current validation outcome.
    row.classList.remove('row-valid', 'row-invalid', 'row-unknown');

    if (!mathMatch) {
        // Math mismatch has highest priority and always marks the row invalid.
        row.classList.add('row-invalid');
    } else if (nameStatus === 'NEW') {
        // Totals are correct, but item identity is unknown in master catalog.
        row.classList.add('row-unknown');
    } else {
        // Both calculations and item mapping are valid (exact or alias match).
        row.classList.add('row-valid');
    }
}

function checkGlobalErrors() {
    let hasMathError = document.querySelectorAll('.row-invalid').length > 0;
    let hasUnknownItem = document.querySelectorAll('.row-unknown').length > 0;
    
    document.getElementById('error-warning').style.display = hasMathError ? 'block' : 'none';
    document.getElementById('orange-warning').style.display = hasUnknownItem ? 'block' : 'none';
}

function calculateRowTotal(input) {
    var row = input.closest('tr');
    var qty = parseFloat(row.querySelector('.qty-input').value) || 0;
    var price = parseFloat(row.querySelector('.price-input').value) || 0;
    var totalField = row.querySelector('.total-input');
    
    totalField.value = (qty * price).toFixed(2);
    validateRow(row);
    checkGlobalErrors();
    updateCalculatedSum();
}

// Called when user selects a mapped product for an unknown (orange) row.
function handleNameMapping(input) {
    let row = input.closest('tr');
    // Convert row state to EXACT after user confirms an existing catalog item.
    row.setAttribute('data-name-status', 'EXACT'); 
    validateRow(row);
    checkGlobalErrors();
}

function reorderNumbers() {
    document.querySelectorAll('#itemsTable tbody tr').forEach((row, index) => {
        row.querySelector('.row-number').innerText = index + 1;
    });
}

function removeRow(btn) {
    btn.closest('tr').remove();
    reorderNumbers(); 
    checkGlobalErrors();
    updateCalculatedSum();
}

function modernClearTable() {
    Swal.fire({
        title: 'Clear All Items?',
        text: "This will wipe the current extraction.",
        icon: 'warning',
        showCancelButton: true,
        confirmButtonColor: '#ef4444',
        background: '#0f172a',
        color: '#fff'
    }).then((result) => {
        if (result.isConfirmed) {
            document.querySelector('#itemsTable tbody').innerHTML = '';
            checkGlobalErrors();
        }
    });
}

document.addEventListener("DOMContentLoaded", function() {
    let score = document.getElementById("accuracy-bar").getAttribute('data-score');
    setTimeout(() => {
        document.getElementById("accuracy-bar").style.width = score + "%";
    }, 200);

    document.querySelectorAll('#itemsTable tbody tr.item-row').forEach(row => {
        validateRow(row);
    });
    checkGlobalErrors();
    updateCalculatedSum();
});

function addRow() {
    var tableBody = document.querySelector("#itemsTable tbody");
    var row = tableBody.insertRow();
    row.className = "item-row";
    row.setAttribute('data-name-status', 'NEW'); // Newly inserted rows start as unknown until mapped.
    row.innerHTML = `
        <td class="ps-4 row-number fw-800 text-muted small"></td> 
        <td><input type="text" name="item_names[]" list="products-list" class="form-control item-name-input" placeholder="Search product..." onchange="handleNameMapping(this)" required></td>
        <td><input type="number" step="any" name="item_qtys[]" class="form-control qty-input" value="0" oninput="calculateRowTotal(this)" required></td>
        <td><input type="number" step="any" name="item_prices[]" class="form-control price-input" value="0" oninput="calculateRowTotal(this)" required></td>
        <td><input type="number" step="any" name="item_totals[]" class="form-control total-input fw-bold" value="0" readonly></td>
        <td class="text-center pe-3"><button type="button" class="btn btn-link text-danger p-0" onclick="removeRow(this)"><i class="bi bi-x-circle-fill"></i></button></td>
    `;
    reorderNumbers(); 
    validateRow(row); 
}
function updateCalculatedSum() {
    let itemTotals = document.querySelectorAll('.total-input');
    let itemsSum = 0;
    itemTotals.forEach(input => itemsSum += parseFloat(input.value || 0));

    // 1. Inputs se Extra Costs uthayen
    let freight = parseFloat(document.querySelector('input[name="freight_a"]').value || 0);
    let logistics = parseFloat(document.querySelector('input[name="logistics_b"]').value || 0);
    let customs = parseFloat(document.querySelector('input[name="douane_c"]').value || 0);
    
    let tva = parseFloat(document.querySelector('input[name="tva"]').value || 0);
    let otherTaxes = parseFloat(document.querySelector('input[name="other_taxes"]').value || 0);

    // 💡 Tip: Agar Freight USD mein hai toh display ke liye convert kar sakte hain (optional)
    // Filhal hum simple addition kar rahe hain reconciliation ke liye
    let finalSum = itemsSum + freight + logistics + customs + tva + otherTaxes;
    
    document.getElementById('calc-sum').innerText = finalSum.toFixed(2) + " DH";

    // 🚀 RECONCILIATION: AI Grand Total se match karein
    let aiTotalElement = document.getElementById('ai-grand-total');
    if (aiTotalElement) {
        let aiTotal = parseFloat(aiTotalElement.innerText) || 0;
        
        // Agar farq 0.5 se zyada hai toh Red, warna Green
        if (Math.abs(finalSum - aiTotal) > 0.5) {
            document.getElementById('calc-sum').classList.replace('text-success', 'text-danger');
            document.getElementById('error-warning').style.display = 'block';
        } else {
            document.getElementById('calc-sum').classList.replace('text-success', 'text-danger'); // reset classes
            document.getElementById('calc-sum').classList.add('text-success');
            document.getElementById('error-warning').style.display = 'none';
        }
    }
}