// Manual stock modal logic: calculate margin-inclusive totals and update UI in real time.
document.addEventListener('DOMContentLoaded', function() {
    const qtyInput = document.getElementById('modal_qty');
    const costInput = document.getElementById('modal_cost');
    const totalDisplay = document.getElementById('modal_total');

    function calculateModalTotal() {
        const qty = parseFloat(qtyInput.value) || 0;
        const base_cost = parseFloat(costInput.value) || 0;
        
        // Apply fixed 5% margin to base cost before calculating displayed total.
        const cost_with_margin = base_cost * 1.05; 
        const total = qty * cost_with_margin;
        
        // Render margin-inclusive total in a user-friendly formatted string.
        totalDisplay.innerText = total.toLocaleString('en-US', {minimumFractionDigits: 2}) + " DH (Inc. 5% Margin)";
    }

    if(qtyInput && costInput) {
        qtyInput.addEventListener('input', calculateModalTotal);
        costInput.addEventListener('input', calculateModalTotal);
    }
});

let searchTimeout;

function debouncedSearch() {
    // Cancel previous pending search to avoid unnecessary repeated filtering on rapid typing.
    clearTimeout(searchTimeout);
    document.getElementById('searchStatus').classList.remove('d-none');

    // Delay execution slightly so filtering triggers only after typing pauses.
    searchTimeout = setTimeout(() => {
        filterSales();
        document.getElementById('searchStatus').classList.add('d-none');
    }, 250);
}

function filterSales() {
    const input = document.getElementById('salesSearch').value.toUpperCase().trim();
    const table = document.getElementById("salesTableUnique");
    if (!table) return;

    const rows = table.querySelectorAll("tbody tr");

    // Use requestAnimationFrame so row visibility updates run on the next paint cycle.
    window.requestAnimationFrame(() => {
        rows.forEach(row => {
            const invText = row.querySelector('.inv-val').innerText.toUpperCase();
            const clientText = row.querySelector('.client-val').innerText.toUpperCase();

            if (invText.includes(input) || clientText.includes(input)) {
                row.style.display = "";
            } else {
                row.style.display = "none";
            }
        });
    });
}

// Shared confirmation dialog helper for dashboard actions.
function modernConfirm(url, title, text, color) {
    Swal.fire({
        title: title || 'Are you sure?',
        text: text || 'This action cannot be undone!',
        icon: 'warning',
        showCancelButton: true,
        confirmButtonColor: color || '#22c55e',
        cancelButtonColor: '#64748b',
        confirmButtonText: 'Yes, proceed!',
        background: '#0f172a',
        color: '#fff',
        borderRadius: '20px'
    }).then((result) => {
        if (result.isConfirmed) {
            window.location.href = url;
        }
    });
}

// Keep monthly PDF report link synchronized with selected month/year filters.
document.addEventListener('DOMContentLoaded', function() {
    const monthSelect = document.getElementById('monthSelect');
    const yearSelect = document.getElementById('yearSelect');
    const downloadBtn = document.getElementById('downloadPdfBtn');
    
    function updateLink() {
        if (downloadBtn && monthSelect && yearSelect && monthSelect.value && yearSelect.value) {
            downloadBtn.href = "/generate_monthly_pdf?month=" + monthSelect.value + "&year=" + yearSelect.value;
        }
    }
    
    if(monthSelect && yearSelect) {
        monthSelect.addEventListener('change', updateLink);
        yearSelect.addEventListener('change', updateLink);
        updateLink();
    }
});

// Client-side inventory table filter by product name.
function filterStock() {
    let input = document.getElementById('stockSearch').value.toUpperCase();
    let table = document.querySelector(".table-hover");
    if(!table) return;
    
    let tr = table.getElementsByTagName("tr");
    for (let i = 1; i < tr.length; i++) {
        let td = tr[i].getElementsByTagName("td")[0];
        if (td) {
            let textValue = td.textContent || td.innerText;
            tr[i].style.display = textValue.toUpperCase().indexOf(input) > -1 ? "" : "none";
        }
    }
}

document.addEventListener("DOMContentLoaded", function() {
        document.querySelectorAll('.ai-progress-bar').forEach(function(bar) {
            bar.style.width = bar.getAttribute('data-width');
        });
    });