"""DNA client interface + a MockDNAClient with realistic Canadian CU data.

Swap MockDNAClient for a real Fiserv DNA client by implementing the same
methods against DNA's API gateway / DNAcreator extensions. The agent code
does not change.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import uuid4


class DNAClient(Protocol):
    def get_member_profile(self, member_id: str) -> dict: ...
    def list_accounts(self, member_id: str) -> list[dict]: ...
    def get_account(self, account_id: str) -> dict | None: ...
    def get_transactions(self, account_id: str, days: int) -> list[dict]: ...
    def create_checking_account(
        self,
        member_id: str,
        nickname: str,
        initial_deposit_cad: Decimal | None,
        source_account_id: str | None,
    ) -> dict: ...


def _mask_account(account_id: str) -> str:
    return f"***{account_id[-4:]}"


class MockDNAClient:
    """In-memory mock of Fiserv DNA. Seeded with one Beem member.

    The data shape mirrors what DNA's read APIs return (after we strip PCI
    fields at the gateway). Numbers and dates are realistic for a Canadian
    CU but no real PII appears.
    """

    def __init__(self) -> None:
        self._today = date(2026, 5, 23)

        self._members: dict[str, dict] = {
            "M12345": {
                "member_id": "M12345",
                "full_name": "Jane Doe",
                "preferred_name": "Jane",
                "email": "jane.doe@example.ca",
                "phone": "+1-416-555-0142",
                "address": {
                    "line1": "123 Main St",
                    "city": "Toronto",
                    "province": "ON",
                    "postal_code": "M5V 2H1",
                    "country": "CA",
                },
                "member_since": "2018-03-15",
                "branch": "Toronto Downtown (#001)",
                "member_type": "Individual",
                "language_preference": "en-CA",
            }
        }

        self._accounts: dict[str, dict] = {
            "CHQ001": {
                "account_id": "CHQ001",
                "member_id": "M12345",
                "product_code": "CHQ-STD",
                "account_type": "Chequing",
                "nickname": "Day-to-Day Chequing",
                "currency": "CAD",
                "ledger_balance_cad": Decimal("4872.31"),
                "available_balance_cad": Decimal("4872.31"),
                "status": "Active",
                "opened_on": "2018-03-15",
            },
            "SAV001": {
                "account_id": "SAV001",
                "member_id": "M12345",
                "product_code": "SAV-STD",
                "account_type": "Savings",
                "nickname": "Emergency Fund",
                "currency": "CAD",
                "ledger_balance_cad": Decimal("18450.00"),
                "available_balance_cad": Decimal("18450.00"),
                "status": "Active",
                "opened_on": "2019-06-01",
            },
            "TFS001": {
                "account_id": "TFS001",
                "member_id": "M12345",
                "product_code": "TFSA-SAV",
                "account_type": "TFSA Savings",
                "nickname": "My TFSA",
                "currency": "CAD",
                "ledger_balance_cad": Decimal("42103.45"),
                "available_balance_cad": Decimal("42103.45"),
                "status": "Active",
                "opened_on": "2020-01-12",
                "tfsa_contribution_room_2026_cad": Decimal("12300.00"),
            },
        }

        self._transactions: dict[str, list[dict]] = {
            "CHQ001": [
                {"date": "2026-05-20", "description": "Payroll Deposit - ACME CORP", "type": "credit", "amount_cad": Decimal("2500.00"), "running_balance_cad": Decimal("4872.31")},
                {"date": "2026-05-18", "description": "Hydro One Bill Payment", "type": "debit", "amount_cad": Decimal("185.43"), "running_balance_cad": Decimal("2372.31")},
                {"date": "2026-05-17", "description": "POS Purchase - Loblaws #1042", "type": "debit", "amount_cad": Decimal("87.22"), "running_balance_cad": Decimal("2557.74")},
                {"date": "2026-05-15", "description": "Interac e-Transfer Sent to M. Doe", "type": "debit", "amount_cad": Decimal("200.00"), "running_balance_cad": Decimal("2644.96")},
                {"date": "2026-05-12", "description": "ATM Withdrawal - Toronto Downtown", "type": "debit", "amount_cad": Decimal("100.00"), "running_balance_cad": Decimal("2844.96")},
                {"date": "2026-05-10", "description": "Payroll Deposit - ACME CORP", "type": "credit", "amount_cad": Decimal("2500.00"), "running_balance_cad": Decimal("2944.96")},
                {"date": "2026-05-05", "description": "Rogers Wireless Bill Payment", "type": "debit", "amount_cad": Decimal("95.00"), "running_balance_cad": Decimal("444.96")},
                {"date": "2026-05-03", "description": "POS Purchase - Tim Hortons #4421", "type": "debit", "amount_cad": Decimal("8.75"), "running_balance_cad": Decimal("539.96")},
                {"date": "2026-05-01", "description": "Rent Payment - 123 Main St Property Mgmt", "type": "debit", "amount_cad": Decimal("1850.00"), "running_balance_cad": Decimal("548.71")},
                {"date": "2026-04-28", "description": "Interac e-Transfer Received from K. Smith", "type": "credit", "amount_cad": Decimal("150.00"), "running_balance_cad": Decimal("2398.71")},
                {"date": "2026-04-26", "description": "Payroll Deposit - ACME CORP", "type": "credit", "amount_cad": Decimal("2500.00"), "running_balance_cad": Decimal("2248.71")},
            ],
            "SAV001": [
                {"date": "2026-05-15", "description": "Pre-Authorized Transfer from Chequing", "type": "credit", "amount_cad": Decimal("250.00"), "running_balance_cad": Decimal("18450.00")},
                {"date": "2026-04-30", "description": "Interest Posting", "type": "credit", "amount_cad": Decimal("31.42"), "running_balance_cad": Decimal("18200.00")},
                {"date": "2026-04-15", "description": "Pre-Authorized Transfer from Chequing", "type": "credit", "amount_cad": Decimal("250.00"), "running_balance_cad": Decimal("18168.58")},
            ],
            "TFS001": [
                {"date": "2026-04-30", "description": "Interest Posting", "type": "credit", "amount_cad": Decimal("103.45"), "running_balance_cad": Decimal("42103.45")},
                {"date": "2026-01-15", "description": "TFSA Contribution from Chequing", "type": "credit", "amount_cad": Decimal("6500.00"), "running_balance_cad": Decimal("42000.00")},
            ],
        }

    def get_member_profile(self, member_id: str) -> dict:
        member = self._members.get(member_id)
        if not member:
            raise KeyError(f"member {member_id} not found")
        return dict(member)

    def list_accounts(self, member_id: str) -> list[dict]:
        return [
            {
                "account_id": a["account_id"],
                "account_id_masked": _mask_account(a["account_id"]),
                "account_type": a["account_type"],
                "nickname": a["nickname"],
                "currency": a["currency"],
                "ledger_balance_cad": str(a["ledger_balance_cad"]),
                "available_balance_cad": str(a["available_balance_cad"]),
                "status": a["status"],
                "opened_on": a["opened_on"],
            }
            for a in self._accounts.values()
            if a["member_id"] == member_id and a["status"] == "Active"
        ]

    def get_account(self, account_id: str) -> dict | None:
        a = self._accounts.get(account_id)
        return dict(a) if a else None

    def get_transactions(self, account_id: str, days: int) -> list[dict]:
        if account_id not in self._transactions:
            return []
        cutoff = self._today - timedelta(days=days)
        out = []
        for tx in self._transactions[account_id]:
            if date.fromisoformat(tx["date"]) >= cutoff:
                out.append({
                    "date": tx["date"],
                    "description": tx["description"],
                    "type": tx["type"],
                    "amount_cad": str(tx["amount_cad"]),
                    "running_balance_cad": str(tx["running_balance_cad"]),
                })
        return out

    def create_checking_account(
        self,
        member_id: str,
        nickname: str,
        initial_deposit_cad: Decimal | None,
        source_account_id: str | None,
    ) -> dict:
        new_id = f"CHQ{uuid4().hex[:6].upper()}"
        new_account = {
            "account_id": new_id,
            "member_id": member_id,
            "product_code": "CHQ-STD",
            "account_type": "Chequing",
            "nickname": nickname,
            "currency": "CAD",
            "ledger_balance_cad": Decimal("0.00"),
            "available_balance_cad": Decimal("0.00"),
            "status": "Active",
            "opened_on": self._today.isoformat(),
        }

        if initial_deposit_cad and initial_deposit_cad > 0 and source_account_id:
            src = self._accounts[source_account_id]
            src["ledger_balance_cad"] -= initial_deposit_cad
            src["available_balance_cad"] -= initial_deposit_cad
            new_account["ledger_balance_cad"] = initial_deposit_cad
            new_account["available_balance_cad"] = initial_deposit_cad
            self._transactions.setdefault(source_account_id, []).insert(
                0,
                {
                    "date": self._today.isoformat(),
                    "description": f"Internal Transfer to new account {nickname}",
                    "type": "debit",
                    "amount_cad": initial_deposit_cad,
                    "running_balance_cad": src["ledger_balance_cad"],
                },
            )
            self._transactions[new_id] = [
                {
                    "date": self._today.isoformat(),
                    "description": f"Opening Deposit from {source_account_id}",
                    "type": "credit",
                    "amount_cad": initial_deposit_cad,
                    "running_balance_cad": initial_deposit_cad,
                }
            ]
        else:
            self._transactions[new_id] = []

        self._accounts[new_id] = new_account
        return {
            "account_id": new_id,
            "account_id_masked": _mask_account(new_id),
            "account_type": new_account["account_type"],
            "nickname": new_account["nickname"],
            "currency": new_account["currency"],
            "ledger_balance_cad": str(new_account["ledger_balance_cad"]),
            "opened_on": new_account["opened_on"],
            "opened_at": datetime.utcnow().isoformat() + "Z",
        }
