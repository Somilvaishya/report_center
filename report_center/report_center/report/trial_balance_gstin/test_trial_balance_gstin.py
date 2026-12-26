from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from report_center.report_center.report.trial_balance_gstin import trial_balance_gstin as tb
from report_center.report_center.report.trial_balance_gstin.trial_balance_gstin import (
	NO_GSTIN,
	UNALLOCATED,
	OpenItem,
	allocate_fifo,
	build_party_balances,
	child_rows,
	closing_outstanding,
	split_account,
)

G1, G2 = "06AAJCK9474A1ZF", "07AAJCK9474A1ZD"
PARENT = {"account": "Creditors - KG", "indent": 3, "currency": "INR", "from_date": None, "to_date": None}


def item(no, day, amount, gstin=G1, voucher_type="Sales Invoice"):
	return OpenItem(voucher_type, no, date(2026, 4, day), amount, gstin)


def group(amount, voucher_type, voucher_no, party="P1", day=1, account="Debtors - KG"):
	return {
		"account": account,
		"party_type": "Customer",
		"party": party,
		"against_voucher_type": voucher_type,
		"against_voucher_no": voucher_no,
		"amount": amount,
		"posting_date": date(2026, 4, day),
	}


class TestAllocateFifo(FrappeTestCase):
	def test_advance_smaller_than_oldest_invoice(self):
		invoices = [item("SI-2", 5, 300), item("SI-1", 1, 1000)]
		remaining, leftover = allocate_fifo(invoices, 400)
		# SI-1 is older although it is listed second
		self.assertEqual(remaining, [300, 600])
		self.assertEqual(leftover, 0)

	def test_advance_spanning_invoices(self):
		invoices = [item("SI-1", 1, 1000), item("SI-2", 5, 300), item("SI-3", 9, 500)]
		remaining, leftover = allocate_fifo(invoices, 1200)
		self.assertEqual(remaining, [0, 100, 500])
		self.assertEqual(leftover, 0)

	def test_advance_exceeding_all_invoices(self):
		remaining, leftover = allocate_fifo([item("SI-1", 1, 1000), item("SI-2", 5, 300)], 1500)
		self.assertEqual(remaining, [0, 0])
		self.assertEqual(leftover, 200)

	def test_no_invoices_and_no_credit(self):
		self.assertEqual(allocate_fifo([], 250), ([], 250))
		self.assertEqual(allocate_fifo([item("SI-1", 1, 80)], 0), ([80], 0))

	def test_same_date_orders_by_voucher_no(self):
		remaining, _ = allocate_fifo([item("SI-B", 1, 100), item("SI-A", 1, 100)], 100)
		self.assertEqual(remaining, [100, 0])

	def test_arguments_are_not_changed(self):
		invoices = [item("SI-1", 1, 1000)]
		allocate_fifo(invoices, 400)
		self.assertEqual(invoices[0].amount, 1000)


class TestSplit(FrappeTestCase):
	def balances(self, groups, invoices=None):
		return build_party_balances(groups, invoices or {})["Debtors - KG"]

	def test_credit_note_without_return_against_goes_fifo_across_gstins(self):
		groups = [
			group(1000, "Sales Invoice", "SI-1", day=1),
			group(600, "Sales Invoice", "SI-2", day=3),
			# a return invoice with no Return Against is owed against itself
			group(-1200, "Sales Invoice", "CN-1", day=10),
		]
		invoices = {
			("Sales Invoice", "SI-1"): {"posting_date": date(2026, 4, 1), "company_gstin": G1},
			("Sales Invoice", "SI-2"): {"posting_date": date(2026, 4, 3), "company_gstin": G2},
		}
		self.assertEqual(split_account(self.balances(groups, invoices)), {G2: 400})

	def test_advance_left_over_and_no_gstin(self):
		groups = [
			group(500, "Sales Invoice", "SI-1", day=5),
			group(200, "Journal Entry", "JV-OPEN", day=1),  # opening balance, no invoice
			group(-900, "Payment Entry", "PE-1", day=8),
		]
		invoices = {("Sales Invoice", "SI-1"): {"posting_date": date(2026, 4, 5), "company_gstin": G1}}
		# the advance clears the older opening JE first, then SI-1, and 200 is left over
		self.assertEqual(split_account(self.balances(groups, invoices)), {UNALLOCATED: -200})

	def test_parties_are_kept_apart(self):
		groups = [
			group(500, "Sales Invoice", "SI-1", party="P1"),
			group(-500, "Payment Entry", "PE-9", party="P2"),
		]
		invoices = {("Sales Invoice", "SI-1"): {"posting_date": date(2026, 4, 1), "company_gstin": G1}}
		# P2's advance must not clear P1's invoice
		self.assertEqual(split_account(self.balances(groups, invoices)), {G1: 500, UNALLOCATED: -500})

	def test_invoice_missing_company_gstin(self):
		groups = [group(700, "Sales Invoice", "SI-1")]
		invoices = {("Sales Invoice", "SI-1"): {"posting_date": date(2026, 4, 1), "company_gstin": None}}
		self.assertEqual(split_account(self.balances(groups, invoices)), {NO_GSTIN: 700})

	def test_buckets_add_up_to_the_party_balance(self):
		groups = [
			group(1000, "Sales Invoice", "SI-1", day=1),
			group(300, "Sales Invoice", "SI-2", day=2),
			group(150, "Journal Entry", "JV-1", day=3),
			group(-1100, "Payment Entry", "PE-1", day=4),
			group(-50, "Journal Entry", "JV-2", day=5),
		]
		invoices = {
			("Sales Invoice", "SI-1"): {"posting_date": date(2026, 4, 1), "company_gstin": G1},
			("Sales Invoice", "SI-2"): {"posting_date": date(2026, 4, 2), "company_gstin": G2},
		}
		buckets = split_account(self.balances(groups, invoices))
		self.assertEqual(buckets, {G2: 150, NO_GSTIN: 150})
		self.assertEqual(sum(buckets.values()), sum(g["amount"] for g in groups))


class TestRows(FrappeTestCase):
	def test_payable_outstanding_shows_as_credit(self):
		rows = child_rows(PARENT, {G1: 800, UNALLOCATED: -100}, is_payable=True)
		self.assertEqual([r["account_name"] for r in rows], [f"GSTIN: {G1}", UNALLOCATED])
		self.assertEqual((rows[0]["closing_debit"], rows[0]["closing_credit"]), (0, 800))
		self.assertEqual((rows[1]["closing_debit"], rows[1]["closing_credit"]), (100, 0))
		self.assertEqual(rows[0]["parent_account"], "Creditors - KG")
		self.assertEqual(rows[0]["indent"], 4)
		self.assertNotEqual(rows[0]["account"], rows[1]["account"])

	def test_receivable_outstanding_shows_as_debit(self):
		rows = child_rows(PARENT, {G1: 800}, is_payable=False)
		self.assertEqual((rows[0]["closing_debit"], rows[0]["closing_credit"]), (800, 0))

	def test_closing_outstanding_sign(self):
		row = {"closing_debit": 0, "closing_credit": 700}
		self.assertEqual(closing_outstanding(row, is_payable=True), 700)
		self.assertEqual(closing_outstanding(row, is_payable=False), -700)


class TestExecute(FrappeTestCase):
	def test_unticked_returns_the_trial_balance_unchanged(self):
		standard = ([{"fieldname": "account"}], [{"account": "Debtors - KG"}])
		with patch.object(tb.trial_balance, "execute", return_value=standard) as core:
			self.assertEqual(tb.execute(frappe._dict(company="KG", split_by_gstin=0)), standard)
		core.assert_called_once()
