// Cost Allocation Result (konsol#269 option E, stage A): what one approved
// Cost Allocation Run allocated, in entity currency. Four views of the run:
// By Department, By Account, Lines, Absorption. Read-only.
// Frappe v16 runs report JS as an IIFE: assign the report explicitly.
frappe.query_reports["Cost Allocation Result"] = {
	filters: [
		{
			fieldname: "run",
			label: __("Run"),
			fieldtype: "Link",
			options: "Cost Allocation Run",
			reqd: 1,
			get_query: () => ({ filters: { docstatus: 1 } }),
		},
		{
			fieldname: "view",
			label: __("View"),
			fieldtype: "Select",
			options: ["By Department", "By Account", "Lines", "Absorption"],
			default: "By Department",
			reqd: 1,
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data._total) {
			value = `<b>${value}</b>`;
		}
		return value;
	},
};
