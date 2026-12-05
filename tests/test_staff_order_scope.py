from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shared import database as db


class StaffOrderScopeTests(unittest.TestCase):
    def test_staff_can_only_update_orders_linked_to_customers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "orders.db"
            with patch.object(db, "DB_PATH", database_path):
                db.init_db()
                with db.get_conn() as conn:
                    staff_id = conn.execute(
                        """
                        INSERT INTO users
                            (name, email, password_hash, role, created_at)
                        VALUES ('Staff', 'staff@example.com', 'test-hash', 'Staff', 'now')
                        """
                    ).lastrowid
                    customer_id = conn.execute(
                        """
                        INSERT INTO users
                            (name, email, password_hash, role, created_at)
                        VALUES ('Customer', 'customer@example.com', 'test-hash', 'Customer', 'now')
                        """
                    ).lastrowid
                    customer_order_id = conn.execute(
                        "INSERT INTO records (customer_user_id, status) VALUES (?, 'Pending')",
                        (customer_id,),
                    ).lastrowid
                    unassigned_order_id = conn.execute(
                        "INSERT INTO records (customer_user_id, status) VALUES (NULL, 'Pending')"
                    ).lastrowid
                    non_customer_order_id = conn.execute(
                        "INSERT INTO records (customer_user_id, status) VALUES (?, 'Pending')",
                        (staff_id,),
                    ).lastrowid

                self.assertTrue(
                    db.update_record_status(
                        staff_id, customer_order_id, "Out for Delivery"
                    )
                )
                self.assertFalse(
                    db.update_record_status(staff_id, unassigned_order_id, "Delivered")
                )
                self.assertFalse(
                    db.update_record_status(
                        staff_id, non_customer_order_id, "Delivered"
                    )
                )


if __name__ == "__main__":
    unittest.main()
