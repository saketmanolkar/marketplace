// Only the admin form uses this helper. Django validates every submitted quantity.
document.addEventListener("DOMContentLoaded", () => {
    const type = document.getElementById("id_listing_type");
    const initial = document.getElementById("id_initial_quantity");
    const stock = document.getElementById("id_add_stock");
    if (!type) return;

    function updateInventory() {
        const auction = type.value !== "FIXED_PRICE";
        if (initial) {
            initial.disabled = auction;
            if (auction) initial.value = "1";
        }
        if (stock) {
            stock.disabled = auction;
            if (auction) stock.value = "0";
        }
    }
    type.addEventListener("change", updateInventory);
    updateInventory();
});
