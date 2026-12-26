# Copyright (c) 2026, Report Center and contributors
# For license information, please see license.txt

"""Standard Trial Balance, with each Receivable / Payable leaf account split by the company's GSTIN.

The rows come from ERPNext's own Trial Balance, unchanged. With "Split by GSTIN" ticked, every
Receivable / Payable leaf gets child rows holding only its closing balance, one per company GSTIN
(the company_gstin of the voucher the balance is owed against, usually a Sales / Purchase Invoice).

Source: Payment Ledger Entry. Per party, the balance against each voucher is:

* something still owing  -> an open item, under that voucher's company_gstin, or "No GSTIN" when the
                            voucher has none (opening JE, for example);
* owed back to the party -> a credit (advance, unlinked credit note, JE).

Credits are applied FIFO to the party's open items, oldest first. What is left over goes to
"Unallocated / Advance". The children always add up to what the Payment Ledger holds; when that
differs from the account's closing in the Trial Balance (a GL entry without a party, for example),
a warning names the account.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import erpnext
import frappe
from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
	get_accounting_dimensions,
	get_dimension_with_children,
)
from erpnext.accounts.report.financial_statements import get_cost_centers_with_children
from erpnext.accounts.report.trial_balance import trial_balance
from frappe import _
from frappe.query_builder.functions import Min, Sum
from frappe.utils import cint, cstr, flt, fmt_money, getdate

NO_GSTIN = "No GSTIN"
UNALLOCATED = "Unallocated / Advance"
CHUNK = 500
# Each voucher's PLE amount is rounded on its own, so the GL total and the PLE total of a big ledger
# can differ by a few paise without anything being wrong.
TOLERANCE = 1.0


@dataclass
class OpenItem:
	"""Something the party still owes (Receivable) or is still owed (Payable), positive."""

	voucher_type: str
	voucher_no: str
	posting_date: date
	amount: float
	gstin: str | None = None


@dataclass
class PartyBalance:
	open_items: list[OpenItem] = field(default_factory=list)
	credit: float = 0.0  # unallocated, positive


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	columns, data = trial_balance.execute(filters)

	if not cint(filters.split_by_gstin) or not data:
		return columns, data

	if not can_split(filters):
		return columns, data

	return columns, add_gstin_rows(data, filters)


def can_split(filters: frappe._dict) -> bool:
	company_currency = erpnext.get_company_currency(filters.company)
	if filters.presentation_currency and filters.presentation_currency != company_currency:
		frappe.msgprint(
			_(
				"Split by GSTIN works in the company currency {0} only. Rows are shown without the split."
			).format(company_currency),
			indicator="orange",
			title=_("GSTIN Split"),
		)
		return False
	return True


# ------------------------------------------------------------------ rows


def add_gstin_rows(data: list[dict], filters: frappe._dict) -> list[dict]:
	account_types = get_party_account_types(filters.company)
	shown = [row.get("account") for row in data if row.get("account") in account_types]
	if not shown:
		return data

	balances = get_party_balances(filters, shown)
	out, mismatches = [], []

	for row in data:
		out.append(row)
		account = row.get("account")
		if account not in account_types:
			continue

		buckets = split_account(balances.get(account, {}))
		is_payable = account_types[account] == "Payable"

		expected = closing_outstanding(row, is_payable)
		difference = flt(expected - sum(buckets.values()), 2)
		if abs(difference) >= TOLERANCE:
			mismatches.append((account, expected, difference))

		out.extend(child_rows(row, buckets, is_payable))

	if mismatches:
		warn_mismatches(mismatches)

	return out


def get_party_account_types(company: str) -> dict[str, str]:
	return dict(
		frappe.get_all(
			"Account",
			filters={
				"company": company,
				"is_group": 0,
				"account_type": ("in", ("Receivable", "Payable")),
			},
			fields=["name", "account_type"],
			as_list=True,
		)
	)


def closing_outstanding(row: dict, is_payable: bool) -> float:
	"""The account's closing as an outstanding: positive when the party owes (R) or is owed (P)."""
	net = flt(row.get("closing_debit")) - flt(row.get("closing_credit"))
	return -net if is_payable else net


def child_rows(parent: dict, buckets: dict[str, float], is_payable: bool) -> list[dict]:
	rows = []
	for bucket in sorted(buckets, key=bucket_sort_key):
		amount = flt(buckets[bucket], 2)
		if not amount:
			continue

		debit, credit = (amount, 0.0) if amount > 0 else (0.0, -amount)
		if is_payable:
			debit, credit = credit, debit

		label = f"GSTIN: {bucket}" if bucket not in (NO_GSTIN, UNALLOCATED) else bucket
		rows.append(
			{
				"account": f"{parent['account']} | {label}",
				"account_name": label,
				"acc_name": label,
				"parent_account": parent["account"],
				"indent": cint(parent.get("indent")) + 1,
				"from_date": parent.get("from_date"),
				"to_date": parent.get("to_date"),
				"currency": parent.get("currency"),
				"is_group_account": 0,
				"is_gstin_row": 1,
				"gstin": bucket,
				"opening_debit": 0.0,
				"opening_credit": 0.0,
				"debit": 0.0,
				"credit": 0.0,
				"closing_debit": debit,
				"closing_credit": credit,
				"has_value": True,
			}
		)
	return rows


def bucket_sort_key(bucket: str) -> tuple[int, str]:
	return (1 if bucket == NO_GSTIN else 2 if bucket == UNALLOCATED else 0, bucket)


def warn_mismatches(mismatches: list[tuple[str, float, float]]) -> None:
	lines = "".join(
		f"<li>{frappe.bold(account)}: {_('closing')} {fmt_money(expected, 2)}, "
		f"{_('not in the GSTIN rows')} {fmt_money(difference, 2)}</li>"
		for account, expected, difference in mismatches
	)
	frappe.msgprint(
		_(
			"For these accounts the GSTIN rows do not add up to the closing balance, because the General "
			"Ledger and the Payment Ledger disagree: for example an entry without a party, or Payment "
			"Ledger rows left behind by a repost."
		)
		+ f"<ul>{lines}</ul>",
		indicator="orange",
		title=_("GSTIN Split"),
	)


# ------------------------------------------------------------------ split (pure)


def split_account(parties: dict[tuple[str, str], PartyBalance]) -> dict[str, float]:
	"""Outstanding per GSTIN bucket for one account, adding up every party of it."""
	buckets: dict[str, float] = defaultdict(float)
	for balance in parties.values():
		remaining, leftover = allocate_fifo(balance.open_items, balance.credit)
		for item, amount in zip(balance.open_items, remaining, strict=True):
			if amount:
				buckets[item.gstin or NO_GSTIN] += amount
		if leftover:
			buckets[UNALLOCATED] -= leftover
	return dict(buckets)


def allocate_fifo(open_invoices: list[OpenItem], unallocated_amount: float) -> tuple[list[float], float]:
	"""Apply a credit to open items, oldest first.

	Returns what is left on each item, in the order given, and the part of the credit that found no
	item. Does not change its arguments.
	"""
	remaining = [flt(item.amount) for item in open_invoices]
	credit = flt(unallocated_amount)
	order = sorted(
		range(len(open_invoices)),
		key=lambda i: (open_invoices[i].posting_date, open_invoices[i].voucher_no),
	)
	for i in order:
		if credit <= 0:
			break
		used = min(credit, remaining[i])
		remaining[i] -= used
		credit -= used
	return remaining, max(credit, 0.0)


def build_party_balances(
	groups: list[dict], invoices: dict[tuple[str, str], dict]
) -> dict[str, dict[tuple[str, str], PartyBalance]]:
	"""Turn per-voucher PLE sums into open items and a credit, per account and party."""
	out: dict[str, dict[tuple[str, str], PartyBalance]] = defaultdict(lambda: defaultdict(PartyBalance))
	for g in groups:
		amount = flt(g["amount"])
		if not amount:
			continue

		balance = out[g["account"]][(cstr(g["party_type"]), cstr(g["party"]))]
		if amount < 0:
			balance.credit -= amount
			continue

		invoice = invoices.get((g["against_voucher_type"], g["against_voucher_no"])) or {}
		balance.open_items.append(
			OpenItem(
				voucher_type=g["against_voucher_type"],
				voucher_no=g["against_voucher_no"],
				posting_date=getdate(invoice.get("posting_date") or g["posting_date"]),
				amount=amount,
				gstin=invoice.get("company_gstin") or None,
			)
		)
	return out


# ------------------------------------------------------------------ data


def get_party_balances(filters: frappe._dict, accounts: list[str]):
	groups = get_ple_groups(filters, accounts)
	invoices = get_invoices(g for g in groups if flt(g["amount"]) > 0)
	return build_party_balances(groups, invoices)


def get_ple_groups(filters: frappe._dict, accounts: list[str]) -> list[dict]:
	"""PLE summed per account, party and the voucher it is owed against, up to To Date."""
	ple = frappe.qb.DocType("Payment Ledger Entry")
	query = (
		frappe.qb.from_(ple)
		.select(
			ple.account,
			ple.party_type,
			ple.party,
			ple.against_voucher_type,
			ple.against_voucher_no,
			Sum(ple.amount).as_("amount"),
			Min(ple.posting_date).as_("posting_date"),
		)
		.where(
			(ple.company == filters.company)
			& (ple.delinked == 0)
			& (ple.account.isin(accounts))
			& (ple.posting_date <= filters.to_date)
		)
		.groupby(ple.account, ple.party_type, ple.party, ple.against_voucher_type, ple.against_voucher_no)
	)

	if filters.cost_center:
		query = query.where(ple.cost_center.isin(get_cost_centers_with_children(filters.cost_center)))
	if filters.project:
		query = query.where(ple.project.isin(filters.project))
	query = apply_finance_book(query, ple, filters)
	query = apply_dimensions(query, ple, filters)

	return query.run(as_dict=True)


def apply_finance_book(query, ple, filters: frappe._dict):
	"""Same finance book rule as the Trial Balance's opening balances."""
	if not frappe.db.count("Finance Book"):
		return query

	books = [cstr(filters.finance_book), ""]
	if filters.get("include_default_book_entries"):
		books.append(cstr(frappe.get_cached_value("Company", filters.company, "default_finance_book")))
	return query.where(ple.finance_book.isin(books) | ple.finance_book.isnull())


def apply_dimensions(query, ple, filters: frappe._dict):
	for dimension in get_accounting_dimensions(as_list=False):
		values = filters.get(dimension.fieldname)
		if not values or not frappe.db.has_column("Payment Ledger Entry", dimension.fieldname):
			continue
		if frappe.get_cached_value("DocType", dimension.document_type, "is_tree"):
			values = get_dimension_with_children(dimension.document_type, values)
		query = query.where(ple[dimension.fieldname].isin(values))
	return query


def get_invoices(groups) -> dict[tuple[str, str], dict]:
	"""company_gstin and posting date of every voucher something is still owed against.

	Not only invoices: India Compliance puts company_gstin on Delivery Note, Purchase Receipt, Journal
	Entry and Payment Entry too, and internal transfers post Delivery Notes / Purchase Receipts to party
	accounts. A voucher type without the field, or a voucher with it blank, falls under "No GSTIN".
	"""
	names: dict[str, set[str]] = defaultdict(set)
	for g in groups:
		if g["against_voucher_type"] and g["against_voucher_no"]:
			names[g["against_voucher_type"]].add(g["against_voucher_no"])

	out = {}
	for doctype, voucher_nos in names.items():
		if not frappe.db.has_column(doctype, "company_gstin"):
			continue
		fields = ["name", "company_gstin"]
		if frappe.db.has_column(doctype, "posting_date"):
			fields.append("posting_date")
		voucher_nos = sorted(voucher_nos)
		for start in range(0, len(voucher_nos), CHUNK):
			for d in frappe.get_all(
				doctype, filters={"name": ("in", voucher_nos[start : start + CHUNK])}, fields=fields
			):
				out[(doctype, d.name)] = d
	return out
