// Ownership Period — the owner pre-fill (konsol#117 pair 1).
//
// Owner Node is required. When it is blank and the owned node is typed, the
// form offers the owned node's tree parent, the one default of the design: the
// server does the same in before_insert / before_validate, but a required
// Link blank on the form never reaches the server, so the form fills it where
// the user can see and change it.
frappe.ui.form.on("Ownership Period", {
	refresh(frm) {
		add_end_holding(frm);
	},
	consolidation_group: prefill_owner,
	data_area_id: prefill_owner,
});

function prefill_owner(frm) {
	if (frm.doc.owner_node || !frm.doc.consolidation_group || frm.doc.docstatus !== 0) {
		return;
	}
	// a blank Link is stored as NULL: ask for "not set", not ""
	const filters = {
		consolidation_group: frm.doc.consolidation_group,
		data_area_id: frm.doc.data_area_id || ["is", "not set"],
	};
	frappe.db.get_value("Consolidation Group", filters, "parent_consolidation_group").then((r) => {
		const parent = r && r.message && r.message.parent_consolidation_group;
		if (parent && !frm.doc.owner_node) {
			frm.set_value("owner_node", parent);
		}
	});
}

// End holding (konsol#762, option A, chosen under the standing rule, not by the
// product owner): a submitted period that is open-ended, or ends later than the
// date the user picks, is end-dated from here. The server refuses a closed
// period, a gap and a missing reason, and records the action as a Comment.
function add_end_holding(frm) {
	if (frm.doc.docstatus !== 1 || frm.is_new()) {
		return;
	}
	frm.add_custom_button(__("End holding"), () => {
		const dialog = new frappe.ui.Dialog({
			title: __("End holding"),
			fields: [
				{ fieldname: "end_date", fieldtype: "Date", label: __("End Date"), reqd: 1, default: frappe.datetime.get_today(), description: __("The last day of the holding.") },
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
			],
			primary_action_label: __("End holding"),
			primary_action(values) {
				frappe.call({
					method: "konsol.consolidation.doctype.ownership_period.ownership_period.end_holding",
					type: "POST",
					args: { name: frm.doc.name, end_date: values.end_date, reason: values.reason },
					freeze: true,
					callback() {
						dialog.hide();
						frm.reload_doc();
					},
				});
			},
		});
		dialog.show();
	});
}
