frappe.ui.form.on("Budget Cycle", {
    onload(frm) {
        // A budget cycle locks authored plan data; actuals are GL-derived and
        // never entered/locked here, so the scenario picker hides 'actual'
        // scenarios. The server-side validate() enforces this regardless of
        // the client.
        frm.set_query("scenario_id", function () {
            return { filters: { scenario_type: ["!=", "actual"] } };
        });
    },

    refresh(frm) {
        // konsol#527 T7: copy a cancelled Cycle's entries into an empty draft.
        // entry_count is counted when the form opens and on save (validate),
        // so an empty Cycle reads 0 here; copy_entries re-checks on the server.
        // cycle_in_first_state is set by the server's onload over the
        // installed workflow: a site may rename its states (review 2).
        const in_first_state = !!(frm.doc.__onload && frm.doc.__onload.cycle_in_first_state);
        const show = !frm.is_new()
            && frm.doc.docstatus === 0
            && in_first_state
            && !frm.doc.entry_count
            && frappe.model.can_create("Budget Entry");
        if (!show) return;

        frm.add_custom_button(__("Copy Entries From…"), () => {
            const dialog = new frappe.ui.Dialog({
                title: __("Copy Entries From"),
                fields: [
                    {
                        fieldname: "source",
                        fieldtype: "Link",
                        label: __("Cancelled Cycle"),
                        options: "Budget Cycle",
                        reqd: 1,
                        default: frm.doc.amended_from,
                        description: __("Copies its Budget Entries and lines into this Cycle through the same checks as an upload. Budget Annual Inputs are not copied."),
                        get_query: () => ({
                            filters: {
                                docstatus: 2,
                                scenario_id: frm.doc.scenario_id,
                                fiscal_year: frm.doc.fiscal_year,
                            },
                        }),
                    },
                ],
                primary_action_label: __("Copy"),
                primary_action(values) {
                    frappe.call({
                        method: "konsol.budget_copy.copy_entries",
                        type: "POST",
                        args: { cycle: frm.doc.name, source: values.source },
                        freeze: true,
                        callback(r) {
                            const out = r.message || {};
                            dialog.hide();
                            // entries counts every entry copied, the empty
                            // ones (copied with no lines) included.
                            frappe.show_alert({
                                message: __("Copied {0} Budget Entries ({1} with no lines) and {2} lines", [
                                    out.entries || 0,
                                    out.empty_entries || 0,
                                    out.lines || 0,
                                ]),
                                indicator: "green",
                            });
                            frm.reload_doc();
                        },
                    });
                },
            });
            dialog.show();
        });
    },
});
