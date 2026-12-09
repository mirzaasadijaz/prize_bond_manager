"""Bond and copy (book) operations."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Collection, Sequence

from ..models import AddResult
from ..processing.numbers import normalize_number
from .core import KEEP, chunks, now_iso


def _iso_date_or_none(text, what: str) -> str | None:
    """Empty -> None; otherwise the text must be a real calendar date written 2026-10-14."""
    value = (text or "").strip() if isinstance(text, str) or text is None else text
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{what} must be a date that looks like 2026-10-14.") from exc


class DuplicateBondError(ValueError):
    """The copy already holds a bond with that number (other copies may)."""


class PositionTakenError(ValueError):
    """Another bond already occupies that position in the copy."""


class CopyNameError(ValueError):
    """A copy with that name already exists."""


# ``same_count`` = how many bonds you hold with this number (this denomination), including
# the bond itself. Above 1 means the number sits in several copies: when it is drawn,
# every one of those bonds wins. A sold bond has no "same number" partners (0).
# ``times_won`` = how often this very bond has won (a bond stays in play after a win, so it
# can win again). ``sale_id`` / ``sold_date`` / ``sold_to`` are set once the bond is sold.
BOND_SELECT = """
SELECT b.id, b.number, b.num, b.denomination, b.purchase_date, b.status,
       b.copy_id, b.position, b.created_at, b.location,
       b.sale_id, b.sold_date, sl.buyer AS sold_to,
       b.last_prize_date, b.highlight, c.highlight AS copy_highlight,
       c.name AS copy_name, c.first_number AS copy_first_number, c.size AS copy_size,
       c.location AS copy_location,
       COALESCE(pw.cnt, 0) AS pending_count,
       CASE WHEN b.sale_id IS NOT NULL THEN 0 ELSE
            (SELECT COUNT(*) FROM bonds o
              WHERE o.num = b.num AND o.denomination = b.denomination
                AND o.sale_id IS NULL) END AS same_count,
       (SELECT COUNT(*) FROM wins x WHERE x.bond_id = b.id) AS times_won
FROM bonds b
LEFT JOIN copies c ON c.id = b.copy_id
LEFT JOIN sales sl ON sl.id = b.sale_id
LEFT JOIN (SELECT bond_id, COUNT(*) AS cnt FROM pending_wins
           WHERE status = 'pending' GROUP BY bond_id) pw ON pw.bond_id = b.id
"""


class BondsMixin:

    # ------------------------------------------------------------ queries

    def list_bonds(
        self,
        won: bool | None = None,
        denomination: int | None = None,
        number_from: int | None = None,
        number_to: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        copy_id: int | None = None,
        sold: bool | None = None,
    ) -> list[dict]:
        """Bonds, optionally filtered. ``sold``: None = all, False = held, True = sold."""
        where: list[str] = []
        params: list = []

        if sold is not None:
            where.append("b.sale_id IS " + ("NOT NULL" if sold else "NULL"))

        if won is not None:
            where.append(
                ("" if won else "NOT ")
                + "EXISTS (SELECT 1 FROM wins x WHERE x.bond_id = b.id)"
            )

        if denomination is not None:
            where.append("b.denomination = ?")
            params.append(denomination)

        if number_from is not None:
            where.append("b.num >= ?")
            params.append(number_from)

        if number_to is not None:
            where.append("b.num <= ?")
            params.append(number_to)

        if date_from:
            where.append("b.purchase_date >= ?")
            params.append(date_from)

        if date_to:
            where.append("b.purchase_date <= ?")
            params.append(date_to)

        if copy_id is not None:
            where.append("b.copy_id = ?")
            params.append(copy_id)

        sql = BOND_SELECT + (" WHERE " + " AND ".join(where) if where else "")
        return self.query(sql + " ORDER BY b.denomination, b.num", params)

    def get_bond(self, bond_id: int) -> dict | None:
        rows = self.query(BOND_SELECT + " WHERE b.id = ?", (bond_id,))
        return rows[0] if rows else None

    def denominations(self) -> list[int]:
        return [
            r["denomination"]
            for r in self.conn.execute(
                "SELECT DISTINCT denomination FROM bonds ORDER BY denomination"
            )
        ]

    def held_keys(
        self,
        denomination: int,
        keys: Sequence[int],
        copy_id: int | None = None,
    ) -> set[int]:
        """Return numbers already held, optionally restricted to one copy."""
        found: set[int] = set()

        for part in chunks(list(keys), 500):
            if not part:
                continue

            marks = ",".join("?" for _ in part)
            sql = (
                f"SELECT num FROM bonds "
                f"WHERE denomination = ? AND num IN ({marks})"
            )
            params: list = [denomination, *part]

            if copy_id is not None:
                sql += " AND copy_id = ?"
                params.append(copy_id)
            else:
                sql += " AND sale_id IS NULL"

            found.update(r["num"] for r in self.conn.execute(sql, params))

        return found

    def _screen(
        self,
        numbers: Sequence[tuple[str, int]],
        denomination: int,
        skip_existing: bool = False,
        skip_keys: Collection[int] | None = None,
        copy_id: int | None = None,
    ) -> tuple[list[int], list[str], int]:
        """Decide which supplied numbers should be inserted."""
        keys = [key for _, key in numbers]
        held = self.held_keys(denomination, keys)

        in_copy = (
            self.held_keys(denomination, keys, copy_id)
            if copy_id is not None
            else set()
        )

        skip = set(skip_keys or ())

        if skip_existing:
            skip |= held

        keep: list[int] = []
        skipped: list[str] = []
        seen: set[int] = set()
        shared = 0

        for i, (display, key) in enumerate(numbers):
            if key in seen or key in in_copy or key in skip:
                skipped.append(display)
                continue

            seen.add(key)
            keep.append(i)
            shared += key in held

        return keep, skipped, shared

    # ------------------------------------------------------------ adding

    def _insert_bonds(
        self,
        items: list[tuple[str, int, int | None, str | None, str | None]],
        denomination: int,
        copy_id: int | None = None,
    ) -> None:
        """Insert (display, key, position, purchase_date, location) as active bonds."""
        now = now_iso()

        self.conn.executemany(
            "INSERT INTO bonds "
            "(number, num, denomination, purchase_date, status, "
            "copy_id, position, created_at, location) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)",
            [
                (
                    display,
                    key,
                    denomination,
                    date or None,
                    copy_id,
                    position,
                    now,
                    (location or "").strip() or None,
                )
                for display, key, position, date, location in items
            ],
        )

    @staticmethod
    def _locations(
        count: int,
        location: str | None,
        locations: Sequence[str | None] | None,
    ) -> list[str | None]:
        """Return one location per bond."""
        common = (location or "").strip() or None

        if not locations:
            return [common] * count

        return [
            (place or "").strip() or common
            for place in locations
        ]

    def add_loose_bonds(
        self,
        numbers: list[tuple[str, int]],
        denomination: int,
        purchase_date: str | None = None,
        dates: Sequence[str | None] | None = None,
        skip_existing: bool = False,
        skip_keys: Collection[int] | None = None,
        location: str | None = None,
        locations: Sequence[str | None] | None = None,
    ) -> AddResult:
        """Add bonds that do not belong to any copy."""
        result = AddResult()

        keep, result.skipped_duplicates, result.shared = self._screen(
            numbers, denomination, skip_existing, skip_keys
        )

        where = self._locations(len(numbers), location, locations)

        fresh = [
            (
                numbers[i][0],
                numbers[i][1],
                None,
                dates[i] if dates else purchase_date,
                where[i],
            )
            for i in keep
        ]

        if fresh:
            with self.tx():
                self._insert_bonds(fresh, denomination)
                self.log(
                    "Bonds added",
                    f"{len(fresh)} bond(s) of Rs {denomination} (no copy)",
                )

        result.added = len(fresh)
        return result

    def add_copy(
        self,
        name: str,
        numbers: list[tuple[str, int]],
        denomination: int,
        purchase_date: str | None = None,
        note: str | None = None,
        dates: Sequence[str | None] | None = None,
        positions: Sequence[int] | None = None,
        skip_existing: bool = False,
        skip_keys: Collection[int] | None = None,
        location: str | None = None,
        locations: Sequence[str | None] | None = None,
    ) -> AddResult:
        """Create a copy whose bonds follow the supplied physical order."""
        result = AddResult()

        if not numbers:
            return result

        count = len(numbers)
        slots = list(positions) if positions else list(range(1, count + 1))

        if len(slots) != count:
            raise ValueError("There must be one position per bond.")

        if any(not isinstance(pos, int) or pos < 1 for pos in slots):
            raise ValueError("Bond positions must be positive integers.")

        if len(set(slots)) != len(slots):
            raise ValueError("A copy cannot have duplicate positions.")

        keep, result.skipped_duplicates, result.shared = self._screen(
            numbers, denomination, skip_existing, skip_keys
        )

        where = self._locations(count, location, locations)

        fresh = [
            (
                numbers[i][0],
                numbers[i][1],
                slots[i],
                dates[i] if dates else purchase_date,
                where[i],
            )
            for i in keep
        ]

        if not fresh:
            return result

        kept_places = {item[4] for item in fresh}
        copy_location = next(iter(kept_places)) if len(kept_places) == 1 else None

        first_index = min(range(count), key=lambda i: slots[i])
        first_number = numbers[first_index][0]

        with self.tx():
            wanted = (name or "").strip() or "Copy"
            final = self.unique_copy_name(wanted)

            if final != wanted:
                result.renamed_copies.append((wanted, final))

            cur = self.conn.execute(
                "INSERT INTO copies "
                "(name, first_number, size, note, created_at, location) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    final,
                    first_number,
                    max(slots),
                    note or None,
                    now_iso(),
                    copy_location,
                ),
            )

            copy_id = cur.lastrowid
            self._insert_bonds(fresh, denomination, copy_id)

            self.log(
                "Copy added",
                f"{final}: {len(fresh)} bond(s) of Rs {denomination}, "
                f"{max(slots)} positions, first bond {first_number}",
            )

        result.added = len(fresh)
        result.copy_ids.append(copy_id)
        result.copy_names.append(final)

        return result

    def _next_position(self, copy_id: int) -> int:
        row = self.conn.execute(
            "SELECT MAX(position) AS m FROM bonds WHERE copy_id = ?",
            (copy_id,),
        ).fetchone()

        copy = self.get_copy(copy_id)

        return max(row["m"] or 0, copy["size"] if copy else 0) + 1

    def append_to_copy(
        self,
        copy_id: int,
        numbers: list[tuple[str, int]],
        denomination: int,
        purchase_date: str | None = None,
        dates: Sequence[str | None] | None = None,
        skip_existing: bool = False,
        skip_keys: Collection[int] | None = None,
        location: str | None = None,
        locations: Sequence[str | None] | None = None,
    ) -> AddResult:
        """Append bonds to an existing copy."""
        copy = self.get_copy(copy_id)

        if copy is None:
            raise ValueError("That copy no longer exists.")

        result = AddResult()

        keep, result.skipped_duplicates, result.shared = self._screen(
            numbers, denomination, skip_existing, skip_keys, copy_id
        )

        start = self._next_position(copy_id)
        where = self._locations(len(numbers), location, locations)

        fresh = [
            (
                numbers[i][0],
                numbers[i][1],
                start + i,
                dates[i] if dates else purchase_date,
                where[i],
            )
            for i in keep
        ]

        if fresh:
            with self.tx():
                self._insert_bonds(fresh, denomination, copy_id)

                self.conn.execute(
                    "UPDATE copies SET size = ? WHERE id = ?",
                    (start + len(numbers) - 1, copy_id),
                )

                self.log(
                    "Bonds added to copy",
                    f"{copy['name']}: {len(fresh)} bond(s) of Rs {denomination}",
                )

            result.copy_ids.append(copy_id)

        result.added = len(fresh)
        return result

    # ------------------------------------------------- edit / delete bonds

    def update_bond(
        self,
        bond_id: int,
        number,
        denomination: int,
        purchase_date: str | None,
        copy_id: int | None,
        position: int | None,
        location=KEEP,
        last_prize_date=KEEP,
    ) -> None:
        """Update a single bond."""
        bond = self.get_bond(bond_id)

        if bond is None:
            raise ValueError("That bond no longer exists.")

        if bond["sale_id"] is not None:
            raise ValueError(
                f"Bond {bond['number']} was sold on {bond['sold_date']}. "
                "Undo the sale on the Sales page before changing it."
            )

        display, key = normalize_number(number)

        if copy_id is not None:
            if self.get_copy(copy_id) is None:
                raise ValueError("That copy no longer exists.")

            dup = self.conn.execute(
                "SELECT id FROM bonds "
                "WHERE copy_id = ? AND denomination = ? AND num = ? AND id <> ?",
                (copy_id, denomination, key, bond_id),
            ).fetchone()

            if dup:
                raise DuplicateBondError(
                    f"That copy already holds bond {display} (Rs {denomination}). "
                    "Different copies may hold the same number, one copy may not."
                )

        if copy_id is None:
            position = None
        else:
            if position is None:
                same_copy = bond["copy_id"] == copy_id and bond["position"]
                position = (
                    bond["position"]
                    if same_copy
                    else self._next_position(copy_id)
                )

            taken = self.conn.execute(
                "SELECT number FROM bonds "
                "WHERE copy_id = ? AND position = ? AND id <> ?",
                (copy_id, position, bond_id),
            ).fetchone()

            if taken:
                raise PositionTakenError(
                    f"Position {position} of that copy is already used "
                    f"by bond {taken['number']}."
                )

        with self.tx():
            self.conn.execute(
                "UPDATE bonds SET number = ?, num = ?, denomination = ?, "
                "purchase_date = ?, copy_id = ?, position = ? WHERE id = ?",
                (
                    display,
                    key,
                    denomination,
                    purchase_date or None,
                    copy_id,
                    position,
                    bond_id,
                ),
            )

            if location is not KEEP:
                self.conn.execute(
                    "UPDATE bonds SET location = ? WHERE id = ?",
                    ((location or "").strip() or None, bond_id),
                )

            if last_prize_date is not KEEP:
                self.conn.execute(
                    "UPDATE bonds SET last_prize_date = ? WHERE id = ?",
                    (last_prize_date or None, bond_id),
                )

            self._drop_skipped_pending(bond_id)

            if copy_id is not None:
                self.conn.execute(
                    "UPDATE copies SET size = MAX(size, ?) WHERE id = ?",
                    (position, copy_id),
                )

                if position == 1:
                    self.conn.execute(
                        "UPDATE copies SET first_number = ? WHERE id = ?",
                        (display, copy_id),
                    )

            self.log("Bond edited", f"{display} (Rs {denomination})")

    # --------------------------------------------------------- BULK EDIT

    def bulk_update_bonds(
        self,
        bond_ids: Sequence[int],
        *,
        copy_id=KEEP,
        purchase_date=KEEP,
        location=KEEP,
        last_prize_date=KEEP,
    ) -> int:
        """Edit multiple bonds atomically.

        KEEP means leave a field unchanged.
        copy_id=None moves bonds to loose storage.
        An integer copy_id moves bonds to that copy.

        Bonds moved to a different copy are appended automatically.
        Bond numbers and denominations are not changed.

        Returns the number of updated bonds.
        """
        ids = list(dict.fromkeys(bond_ids))

        if not ids:
            raise ValueError("Select at least one bond.")

        if any(
            not isinstance(bond_id, int)
            or isinstance(bond_id, bool)
            or bond_id <= 0
            for bond_id in ids
        ):
            raise ValueError("Invalid bond selection.")

        if all(
            value is KEEP
            for value in (
                copy_id,
                purchase_date,
                location,
                last_prize_date,
            )
        ):
            raise ValueError("Choose at least one field to update.")

        # Normalize common editable values before starting the transaction.
        new_purchase_date = (
            _iso_date_or_none(purchase_date, "The purchase date")
            if purchase_date is not KEEP
            else KEEP
        )

        new_location = (
            (location or "").strip() or None
            if location is not KEEP
            else KEEP
        )

        new_last_prize_date = (
            _iso_date_or_none(last_prize_date, "The last-prize date")
            if last_prize_date is not KEEP
            else KEEP
        )

        changed = 0

        with self.tx():
            bonds: dict[int, dict] = {}

            # Fetch all selected records in SQLite-safe chunks.
            for part in chunks(ids, 500):
                if not part:
                    continue

                marks = ",".join("?" for _ in part)

                rows = self.conn.execute(
                    f"SELECT id, number, num, denomination, purchase_date, "
                    f"copy_id, position, sale_id, sold_date "
                    f"FROM bonds WHERE id IN ({marks})",
                    tuple(part),
                ).fetchall()

                bonds.update(
                    {row["id"]: dict(row) for row in rows}
                )

            missing = [
                bond_id for bond_id in ids
                if bond_id not in bonds
            ]

            if missing:
                raise ValueError(
                    f"These bonds no longer exist: {missing}"
                )

            # Reject the whole operation if any bond has been sold.
            for bond_id in ids:
                bond = bonds[bond_id]

                if bond["sale_id"] is not None:
                    raise ValueError(
                        f"Bond {bond['number']} was sold on "
                        f"{bond['sold_date']}. Undo the sale on the "
                        "Sales page before changing it."
                    )

            # Validate the destination copy.
            if copy_id is not KEEP and copy_id is not None:
                target_copy = self.get_copy(copy_id)

                if target_copy is None:
                    raise ValueError(
                        "The destination copy no longer exists."
                    )

            new_positions: dict[int, int | None] = {}

            if copy_id is not KEEP:
                if copy_id is None:
                    # Loose bonds have no physical copy position.
                    new_positions = {
                        bond_id: None for bond_id in ids
                    }

                else:
                    # A bond already in the destination retains its position.
                    moving_ids = [
                        bond_id for bond_id in ids
                        if bonds[bond_id]["copy_id"] != copy_id
                    ]
                    moving_set = set(moving_ids)

                    # Detect duplicate numbers among selected bonds going
                    # into the destination. Denomination is part of the key.
                    seen_numbers: set[tuple[int, int]] = set()

                    for bond_id in ids:
                        bond = bonds[bond_id]
                        number_key = (
                            bond["denomination"],
                            bond["num"],
                        )

                        if number_key in seen_numbers:
                            # A selected bond that already belongs to the
                            # destination should not conflict with itself.
                            # The conflict matters only when at least one
                            # selected bond is actually moving.
                            if (
                                bond_id in moving_set
                                or any(
                                    other_id in moving_set
                                    and bonds[other_id]["denomination"]
                                    == bond["denomination"]
                                    and bonds[other_id]["num"] == bond["num"]
                                    for other_id in ids
                                )
                            ):
                                raise DuplicateBondError(
                                    f"Duplicate bond number {bond['number']} "
                                    f"(Rs {bond['denomination']}) in the "
                                    "selected bonds."
                                )

                        seen_numbers.add(number_key)

                    # Check what the destination already holds with ONE query (not one
                    # per moving bond: that took 25 s for 20,000 bonds).  Every selected
                    # bond is left out because it is processed as part of this operation.
                    selected = set(ids)
                    held_there = {
                        (row["denomination"], row["num"]): row["number"]
                        for row in self.conn.execute(
                            "SELECT id, denomination, num, number FROM bonds "
                            "WHERE copy_id = ?", (copy_id,))
                        if row["id"] not in selected
                    }

                    for bond_id in moving_ids:
                        bond = bonds[bond_id]
                        existing = held_there.get(
                            (bond["denomination"], bond["num"]))

                        if existing is not None:
                            raise DuplicateBondError(
                                f"Copy '{target_copy['name']}' already "
                                f"holds bond {existing} "
                                f"(Rs {bond['denomination']})."
                            )

                    # Preserve the positions of bonds already in the
                    # destination and append the moved bonds in selection order.
                    for bond_id in ids:
                        if bond_id not in moving_set:
                            new_positions[bond_id] = bonds[bond_id]["position"]

                    next_position = self._next_position(copy_id)

                    for bond_id in moving_ids:
                        new_positions[bond_id] = next_position
                        next_position += 1

            # Apply updates. Only explicitly requested fields are changed.
            for bond_id in ids:
                assignments: list[str] = []
                params: list = []

                if copy_id is not KEEP:
                    assignments.extend(["copy_id = ?", "position = ?"])
                    params.extend(
                        [copy_id, new_positions[bond_id]]
                    )

                if purchase_date is not KEEP:
                    assignments.append("purchase_date = ?")
                    params.append(new_purchase_date)

                if location is not KEEP:
                    assignments.append("location = ?")
                    params.append(new_location)

                if last_prize_date is not KEEP:
                    assignments.append("last_prize_date = ?")
                    params.append(new_last_prize_date)

                params.append(bond_id)

                self.conn.execute(
                    f"UPDATE bonds SET {', '.join(assignments)} "
                    "WHERE id = ?",
                    params,
                )

                if (
                    purchase_date is not KEEP
                    or last_prize_date is not KEEP
                ):
                    self._drop_skipped_pending(bond_id)

                changed += 1

            # Refresh metadata for the destination copy.
            if copy_id is not KEEP and copy_id is not None:
                max_position = self.conn.execute(
                    "SELECT MAX(position) AS m FROM bonds WHERE copy_id = ?",
                    (copy_id,),
                ).fetchone()["m"] or 0

                self.conn.execute(
                    "UPDATE copies SET size = MAX(size, ?) WHERE id = ?",
                    (max_position, copy_id),
                )

                first = self.conn.execute(
                    "SELECT number FROM bonds "
                    "WHERE copy_id = ? AND position = 1 LIMIT 1",
                    (copy_id,),
                ).fetchone()

                if first:
                    self.conn.execute(
                        "UPDATE copies SET first_number = ? WHERE id = ?",
                        (first["number"], copy_id),
                    )

            self.log(
                "Bonds bulk edited",
                f"{changed} bond(s) updated",
            )

        return changed

    # ------------------------------------------------ BULK EDIT COPIES

    def bulk_update_copy_price(
        self,
        copy_ids: Sequence[int],
        denomination: int,
    ) -> dict:
        """Set the price (denomination) of every bond still held in the given copies.

        Sold bonds are left alone: a sale is a snapshot and keeps the face value
        it was sold at.  The whole operation is atomic; if any copy would end up
        holding the same number twice at the new price, nothing is changed.

        Returns ``{"copies", "updated", "sold_skipped", "pending_removed"}``.
        """
        ids = list(dict.fromkeys(copy_ids))

        if not ids:
            raise ValueError("Select at least one copy.")

        if any(
            not isinstance(i, int) or isinstance(i, bool) or i <= 0
            for i in ids
        ):
            raise ValueError("Invalid copy selection.")

        if (
            not isinstance(denomination, int)
            or isinstance(denomination, bool)
            or denomination <= 0
        ):
            raise ValueError("Enter a valid price greater than zero.")

        updated = sold_skipped = pending_removed = 0

        with self.tx():
            names: dict[int, str] = {}

            for part in chunks(ids, 500):
                marks = ",".join("?" for _ in part)
                for row in self.conn.execute(
                    f"SELECT id, name FROM copies WHERE id IN ({marks})",
                    tuple(part),
                ):
                    names[row["id"]] = row["name"]

            missing = [i for i in ids if i not in names]
            if missing:
                raise ValueError(f"These copies no longer exist: {missing}")

            # A copy may not hold one number twice at the same price.
            for copy_id in ids:
                dup = self.conn.execute(
                    "SELECT number FROM bonds "
                    "WHERE copy_id = ? AND sale_id IS NULL "
                    "GROUP BY num HAVING COUNT(*) > 1 LIMIT 1",
                    (copy_id,),
                ).fetchone()

                if dup:
                    raise DuplicateBondError(
                        f"Copy '{names[copy_id]}' holds bond {dup['number']} "
                        "more than once (at different prices), so all of its "
                        f"bonds cannot become Rs {denomination:,}."
                    )

                clash = self.conn.execute(
                    "SELECT s.number FROM bonds s "
                    "WHERE s.copy_id = ? AND s.sale_id IS NOT NULL "
                    "AND s.denomination = ? AND s.num IN ("
                    "SELECT h.num FROM bonds h "
                    "WHERE h.copy_id = ? AND h.sale_id IS NULL "
                    "AND h.denomination <> ?) LIMIT 1",
                    (copy_id, denomination, copy_id, denomination),
                ).fetchone()

                if clash:
                    raise DuplicateBondError(
                        f"Copy '{names[copy_id]}' already has a sold bond "
                        f"{clash['number']} at Rs {denomination:,}."
                    )

            for part in chunks(ids, 500):
                marks = ",".join("?" for _ in part)

                sold_skipped += self.conn.execute(
                    f"SELECT COUNT(*) AS n FROM bonds "
                    f"WHERE copy_id IN ({marks}) AND sale_id IS NOT NULL",
                    tuple(part),
                ).fetchone()["n"]

                # Matches found for a draw of another price no longer apply.
                pending_removed += self.conn.execute(
                    f"DELETE FROM pending_wins WHERE status = 'pending' "
                    f"AND bond_id IN (SELECT id FROM bonds "
                    f"WHERE copy_id IN ({marks}) AND sale_id IS NULL) "
                    f"AND draw_id IN (SELECT id FROM draws "
                    f"WHERE denomination IS NOT NULL AND denomination <> ?)",
                    (*part, denomination),
                ).rowcount

                updated += self.conn.execute(
                    f"UPDATE bonds SET denomination = ? "
                    f"WHERE copy_id IN ({marks}) AND sale_id IS NULL "
                    f"AND denomination <> ?",
                    (denomination, *part, denomination),
                ).rowcount

            self.log(
                "Copies bulk edited",
                f"{len(ids)} copy/copies set to Rs {denomination:,} "
                f"({updated} bond(s) changed)",
            )

        return {
            "copies": len(ids),
            "updated": updated,
            "sold_skipped": sold_skipped,
            "pending_removed": pending_removed,
        }

    # ----------------------------------------------------- pending wins

    def _drop_skipped_pending(self, bond_id: int) -> None:
        """Remove pending matches invalidated by purchase or last-prize dates."""
        self.conn.execute(
            "DELETE FROM pending_wins "
            "WHERE status = 'pending' AND bond_id = ? AND draw_id IN ("
            "SELECT d.id FROM draws d JOIN bonds b ON b.id = ? WHERE "
            "(b.purchase_date IS NOT NULL AND b.purchase_date <> '' "
            " AND b.purchase_date > d.draw_date) "
            "OR (b.last_prize_date IS NOT NULL AND b.last_prize_date <> '' "
            " AND d.draw_date <= b.last_prize_date))",
            (bond_id, bond_id),
        )

    def set_highlight(
        self,
        kind: str,
        ids: Sequence[int],
        colour: str | None,
    ) -> int:
        """Set or remove a highlight colour on bonds or copies."""
        if kind not in ("bonds", "copies"):
            raise ValueError("kind must be 'bonds' or 'copies'")

        if colour is not None and not re.fullmatch(
            r"#[0-9a-fA-F]{6}", colour
        ):
            raise ValueError("The colour must look like #FDE68A.")

        changed = 0

        with self.tx():
            for part in chunks(list(ids), 500):
                if not part:
                    continue

                marks = ",".join("?" for _ in part)

                changed += self.conn.execute(
                    f"UPDATE {kind} SET highlight = ? "
                    f"WHERE id IN ({marks})",
                    (colour, *part),
                ).rowcount

        return changed

    def delete_bonds(self, ids: Sequence[int]) -> int:
        """Delete the selected bonds."""
        removed = 0

        with self.tx():
            for part in chunks(list(ids), 500):
                if not part:
                    continue

                marks = ",".join("?" for _ in part)

                removed += self.conn.execute(
                    f"DELETE FROM bonds WHERE id IN ({marks})",
                    tuple(part),
                ).rowcount

            if removed:
                self.log(
                    "Bonds deleted",
                    f"{removed} bond(s) removed",
                )

        return removed

    # ------------------------------------------------------------- copies

    def list_copies(self) -> list[dict]:
        return self.query(
            """
            SELECT c.id, c.name, c.first_number, c.size, c.note, c.location, c.created_at,
                   c.highlight,
                   COALESCE(SUM(b.sale_id IS NULL), 0) AS bonds,
                   COALESCE(SUM(b.sale_id IS NOT NULL), 0) AS sold,
                   COALESCE(SUM(EXISTS (SELECT 1 FROM wins x WHERE x.bond_id = b.id)), 0) AS won,
                   MIN(b.denomination) AS min_denomination,
                   MAX(b.denomination) AS max_denomination,
                   MIN(b.purchase_date) AS purchase_date
            FROM copies c LEFT JOIN bonds b ON b.copy_id = c.id
            GROUP BY c.id ORDER BY c.id
            """
        )

    def get_copy(self, copy_id: int) -> dict | None:
        rows = self.query(
            "SELECT * FROM copies WHERE id = ?",
            (copy_id,),
        )
        return rows[0] if rows else None

    def copy_bonds(self, copy_id: int) -> list[dict]:
        return self.query(
            BOND_SELECT
            + " WHERE b.copy_id = ? ORDER BY b.position, b.num",
            (copy_id,),
        )

    def copy_keys_by_name(self, name: str) -> set[tuple[int, int]]:
        """``{(price, number key)}`` of every bond (held or sold) in the copy called ``name``
        (not case sensitive); empty when there is no such copy."""
        rows = self.conn.execute(
            "SELECT b.denomination, b.num FROM bonds b JOIN copies c ON c.id = b.copy_id "
            "WHERE c.name = ? COLLATE NOCASE", ((name or "").strip(),)).fetchall()
        return {(r[0], r[1]) for r in rows}

    def copy_name_taken(
        self,
        name: str,
        exclude_id: int | None = None,
    ) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM copies "
            "WHERE name = ? COLLATE NOCASE AND id <> ?",
            (name.strip(), -1 if exclude_id is None else exclude_id),
        ).fetchone()

        return row is not None

    def unique_copy_name(
        self,
        base: str,
        exclude_id: int | None = None,
    ) -> str:
        base = (base or "").strip() or "Copy"
        name, n = base, 1

        while self.copy_name_taken(name, exclude_id):
            n += 1
            name = f"{base} ({n})"

        return name

    def suggest_copy_names(
        self,
        count: int,
        prefix: str = "Copy",
    ) -> list[str]:
        """Suggest the next available sequential copy names."""
        pattern = re.compile(
            rf"^{re.escape(prefix)} (\d+)$",
            re.IGNORECASE,
        )

        highest = 0

        for row in self.conn.execute("SELECT name FROM copies"):
            match = pattern.match(row["name"])

            if match:
                highest = max(highest, int(match.group(1)))

        return [
            f"{prefix} {highest + i}"
            for i in range(1, count + 1)
        ]

    def rename_copy(
        self,
        copy_id: int,
        name: str,
        note: str | None = None,
        location=KEEP,
        apply_to_bonds: bool = False,
    ) -> None:
        """Change a copy's name, note and optionally its location."""
        name = (name or "").strip()

        if not name:
            raise CopyNameError("The copy needs a name.")

        if self.copy_name_taken(name, copy_id):
            raise CopyNameError(
                f"A copy named '{name}' already exists."
            )

        with self.tx():
            self.conn.execute(
                "UPDATE copies SET name = ?, note = ? WHERE id = ?",
                (name, note or None, copy_id),
            )

            if location is not KEEP:
                place = (location or "").strip() or None

                self.conn.execute(
                    "UPDATE copies SET location = ? WHERE id = ?",
                    (place, copy_id),
                )

                if apply_to_bonds:
                    self.conn.execute(
                        "UPDATE bonds SET location = ? "
                        "WHERE copy_id = ? AND sale_id IS NULL",
                        (place, copy_id),
                    )

            self.log("Copy edited", name)

    def delete_copy(
        self,
        copy_id: int,
        delete_bonds: bool = False,
    ) -> int:
        """Delete a copy and either delete its bonds or keep them as loose bonds."""
        copy = self.get_copy(copy_id)

        if copy is None:
            return 0

        with self.tx():
            if delete_bonds:
                count = self.conn.execute(
                    "DELETE FROM bonds WHERE copy_id = ?",
                    (copy_id,),
                ).rowcount
            else:
                count = self.conn.execute(
                    "UPDATE bonds SET copy_id = NULL, position = NULL "
                    "WHERE copy_id = ?",
                    (copy_id,),
                ).rowcount

            self.conn.execute(
                "DELETE FROM copies WHERE id = ?",
                (copy_id,),
            )

            verb = "deleted" if delete_bonds else "kept as loose bonds"

            self.log(
                "Copy deleted",
                f"{copy['name']} ({count} bond(s) {verb})",
            )

        return count