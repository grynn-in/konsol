// Group Allocated Profit and Loss (konsol#269 option E, final stage): each department's
// profit and loss after allocation across a consolidation group, in the group's currency,
// at the rates and shares the consolidated trial balance applies. A tree: member, its
// accounts, and a "Profit after allocation" line per member (profit positive, konsol#562).
// Read-only. Frappe v16 runs report JS as an IIFE: assign the report explicitly.
frappe.query_reports["Group Allocated Profit and Loss"] = {
	filters: [
		{
			fieldname: "consolidation_group",
			label: __("Consolidation Group"),
			fieldtype: "Link",
			options: "Consolidation Group",
			reqd: 1,
		},
		{
			fieldname: "scenario",
			label: __("Scenario"),
			fieldtype: "Link",
			options: "Scenario",
			reqd: 1,
			description: __("The actual scenario the runs were built on."),
		},
		{
			fieldname: "fiscal_year",
			label: __("Fiscal Year"),
			fieldtype: "Int",
			reqd: 1,
		},
		{
			fieldname: "fiscal_period",
			label: __("Fiscal Period"),
			fieldtype: "Int",
			reqd: 1,
		},
		{
			fieldname: "year_to_date",
			label: __("Year to Date"),
			fieldtype: "Check",
			default: 0,
			description: __("Sum periods 1 to the Fiscal Period."),
		},
		{
			fieldname: "allocation_dimension",
			label: __("Dimension"),
			fieldtype: "Link",
			options: "Dimension",
			description: __("The dimension the runs allocate on. Leave blank when the slice has one."),
		},
		{
			fieldname: "member",
			label: __("Member"),
			fieldtype: "Data",
			description: __("One member of the dimension; Unassigned for rows with no value."),
		},
	],

	tree: true,
	name_field: "key",
	parent_field: "parent_key",
	initial_depth: 2,

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && (data._total || data._member)) {
			value = `<b>${value}</b>`;
		} else if (data && data._profit) {
			value = `<i>${value}</i>`;
		}
		return value;
	},
};
