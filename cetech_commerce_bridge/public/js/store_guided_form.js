// Over ERPNext's own Sales Order, Delivery Note, Payment Entry, Sales Invoice and Shipment: the line of the
// order of a shop that the document belongs to (store_guided_orders.js, which says what it shows).
// A document of no shop's order shows nothing. Looking changes nothing.
;if (window.storeGuided) {
	window.storeGuided.wire();
}
