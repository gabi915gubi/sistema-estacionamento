from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from database import connection_scope
from services import ParkingError, ParkingService


class ParkingServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_estacionamento.db"
        self.service = ParkingService(self.db_path, hourly_rate="5.00")
        self.vacancies = self.service.list_vacancies()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_initial_database_has_reference_vacancies(self) -> None:
        self.assertEqual(len(self.vacancies), 20)
        self.assertEqual(len(self.service.list_vacancies(free_only=True)), 20)

    def test_register_entry_normalizes_plate_and_occupies_vacancy(self) -> None:
        vacancy_id = self.vacancies[0]["id"]
        record_id = self.service.register_entry(
            "abc-1234", vacancy_id, now=datetime(2026, 12, 29, 9, 30, 0)
        )
        record = next(item for item in self.service.list_records() if item["id"] == record_id)
        self.assertEqual(record["placa"], "ABC1234")
        self.assertEqual(record["status"], "Dentro")
        self.assertEqual(record["vaga"], "A-01")
        self.assertEqual(len(self.service.list_vacancies(free_only=True)), 19)

    def test_duplicate_active_plate_is_rejected(self) -> None:
        self.service.register_entry("ABC1234", self.vacancies[0]["id"])
        with self.assertRaisesRegex(ParkingError, "entrada ativa"):
            self.service.register_entry("abc-1234", self.vacancies[1]["id"])

    def test_occupied_vacancy_is_rejected(self) -> None:
        self.service.register_entry("ABC1234", self.vacancies[0]["id"])
        with self.assertRaisesRegex(ParkingError, "já está ocupada"):
            self.service.register_entry("DEF5678", self.vacancies[0]["id"])

    def test_invalid_plate_is_rejected(self) -> None:
        with self.assertRaises(ParkingError):
            self.service.register_entry("ABC12", self.vacancies[0]["id"])

    def test_exit_calculates_across_midnight_and_releases_vacancy(self) -> None:
        vacancy_id = self.vacancies[0]["id"]
        self.service.register_entry(
            "ABC1234", vacancy_id, now=datetime(2026, 12, 28, 22, 30, 0)
        )
        result = self.service.register_exit("ABC1234", now=datetime(2026, 12, 29, 0, 10, 0))
        self.assertEqual(result["horas_cobradas"], 2)
        self.assertEqual(result["valor"], 10)
        self.assertEqual(len(self.service.list_vacancies(free_only=True)), 20)
        record = self.service.list_records()[0]
        self.assertEqual(record["data_saida"], "2026-12-29")
        self.assertEqual(record["status"], "Fora")

    def test_minimum_charge_is_one_hour(self) -> None:
        vacancy_id = self.vacancies[0]["id"]
        self.service.register_entry("ABC1234", vacancy_id, now=datetime(2026, 12, 29, 9, 0, 0))
        result = self.service.register_exit("ABC1234", now=datetime(2026, 12, 29, 9, 0, 1))
        self.assertEqual(result["horas_cobradas"], 1)
        self.assertEqual(result["valor"], 5)

    def test_active_record_cannot_be_deleted(self) -> None:
        record_id = self.service.register_entry("ABC1234", self.vacancies[0]["id"])
        with self.assertRaisesRegex(ParkingError, "ainda está no pátio"):
            self.service.delete_record(record_id)

    def test_active_legacy_record_can_be_assigned_a_vacancy(self) -> None:
        with connection_scope(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO estacionamento (placa, data, entrada, status)
                VALUES ('ABC1234', '2026-12-29', '08:00:00', 'Dentro')
                """
            )
            record_id = cursor.lastrowid
        free_id = self.service.list_vacancies(free_only=True)[0]["id"]
        self.service.assign_vacancy(record_id, free_id)
        self.assertFalse(self.service.list_active_unassigned())

    def test_old_database_is_migrated_without_losing_records(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        connection.execute(
            """
            CREATE TABLE estacionamento (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                placa TEXT,
                data TEXT,
                entrada TEXT,
                saida TEXT,
                valor REAL,
                status TEXT
            )
            """
        )
        connection.execute(
            """INSERT INTO estacionamento (placa, data, entrada, status)
               VALUES ('GHI1234', '2026-12-28', '10:15:00', 'Dentro')"""
        )
        connection.commit()
        connection.close()

        migrated = ParkingService(legacy_path)
        records = migrated.list_records()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["placa"], "GHI1234")
        self.assertIsNone(records[0]["vaga_id"])
        self.assertEqual(len(migrated.list_active_unassigned()), 1)
        self.assertEqual(len(migrated.list_vacancies()), 20)

    def test_legacy_duplicate_active_plates_are_reported_without_data_loss(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy_duplicates.db"
        connection = sqlite3.connect(legacy_path)
        connection.execute(
            """
            CREATE TABLE estacionamento (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                placa TEXT, data TEXT, entrada TEXT, saida TEXT, valor REAL, status TEXT
            )
            """
        )
        connection.executemany(
            "INSERT INTO estacionamento (placa, data, entrada, status) VALUES (?, ?, ?, 'Dentro')",
            [("abc1234", "2026-12-28", "10:00:00"), ("ABC1234", "2026-12-28", "10:05:00")],
        )
        connection.commit()
        connection.close()

        migrated = ParkingService(legacy_path)
        self.assertTrue(migrated.startup_warnings)
        self.assertEqual(len(migrated.list_records()), 2)
        with self.assertRaisesRegex(ParkingError, "mais de uma entrada ativa"):
            migrated.register_exit("ABC1234", now=datetime(2026, 12, 29, 10, 0, 0))


if __name__ == "__main__":
    unittest.main()
