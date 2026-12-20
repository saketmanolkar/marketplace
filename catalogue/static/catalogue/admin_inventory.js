// Only the admin form uses this helper. Django validates every submitted quantity.
document.addEventListener("DOMContentLoaded", () => {
    const type = document.getElementById("id_listing_type");
    const initial = document.getElementById("id_initial_quantity");
    const stock = document.getElementById("id_add_stock");
    const price = document.getElementById("id_price");
    const label = document.querySelector('label[for="id_price"]');
    const terms = document.querySelector("fieldset.auction-terms");
    if (!type) return;

    // Preserve server-side locks on auctions that have already started.
    const editable = terms ? terms.querySelectorAll("input:not(:disabled)") : [];
    const priceLocked = price && price.disabled;
    function updateInventory() {
        const auction = type.value !== "FIXED_PRICE";
        if (terms) {
            terms.hidden = !auction;
            for (const input of editable) {
                // Disabled inputs stay out of the submitted form when switching to fixed price.
                input.disabled = !auction;
                input.required = auction && !terms.querySelector("[data-optional-round]");
            }
        }
        if (price) {
            // Only a pure auction gets its entire pricing configuration from the auction terms.
            const hide = type.value === "AUCTION";
            price.closest(".form-row").hidden = hide;
            price.disabled = priceLocked || hide;
            price.required = !price.disabled;
            label.textContent = type.value === "AUCTION_BUY_NOW" ? "Buy Now price:" : "Price:";
        }
        // New auctions always create one unit. Existing auctions cannot receive extra stock.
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
    // Set the initial state on page load, including when Django redisplays a failed submission.
    updateInventory();
});
