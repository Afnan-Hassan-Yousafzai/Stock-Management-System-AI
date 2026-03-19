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
    // 1. Items ka sum nikalna
    let itemTotals = document.querySelectorAll('.total-input');
    let itemsSum = 0;
    itemTotals.forEach(input => {
        itemsSum += parseFloat(input.value || 0);
    });

    // 2. Inputs se Extra Costs uthana (Safe tareeqe se taake JS crash na ho)
    let freightInput = document.querySelector('input[name="freight_a"]');
    let logisticsInput = document.querySelector('input[name="logistics_b"]');
    let customsInput = document.querySelector('input[name="douane_c"]');
    let tvaInput = document.querySelector('input[name="tva"]');
    let otherTaxesInput = document.querySelector('input[name="other_taxes"]');

    let freight = freightInput ? parseFloat(freightInput.value || 0) : 0;
    let logistics = logisticsInput ? parseFloat(logisticsInput.value || 0) : 0;
    let customs = customsInput ? parseFloat(customsInput.value || 0) : 0;
    let tva = tvaInput ? parseFloat(tvaInput.value || 0) : 0;
    let otherTaxes = otherTaxesInput ? parseFloat(otherTaxesInput.value || 0) : 0;

    // 3. Final Sum Calculation
    let finalSum = itemsSum + freight + logistics + customs + tva + otherTaxes;
    
    let calcSumElement = document.getElementById('calc-sum');
    if (calcSumElement) {
        calcSumElement.innerText = finalSum.toFixed(2) + " USD";
    }

    // 4. 🚀 RECONCILIATION: AI Grand Total se match karein
    let aiTotalElement = document.getElementById('ai-grand-total');
    let errorWarningElement = document.getElementById('error-warning');

    if (aiTotalElement && calcSumElement) {
        let aiTotal = parseFloat(aiTotalElement.innerText) || 0;
        
        // Agar farq 0.5 se zyada hai toh Red (Danger), warna Green (Success)
        if (Math.abs(finalSum - aiTotal) > 0.5) {
            // 🔥 BUG FIX: Sahi tareeqe se classes remove aur add ki hain
            calcSumElement.classList.remove('text-success');
            calcSumElement.classList.add('text-danger');
            if (errorWarningElement) errorWarningElement.style.display = 'block';
        } else {
            // 🔥 BUG FIX: Yahan red ko hata kar wapas green karna hai
            calcSumElement.classList.remove('text-danger');
            calcSumElement.classList.add('text-success');
            if (errorWarningElement) errorWarningElement.style.display = 'none';
        }
    }
}