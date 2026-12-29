"""Regras de negócio do Sistema de Estacionamento."""
from __future__ import annotations

import math
import re
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from database import DEFAULT_DB_PATH, connect, connection_scope, initialize_database


PLATE_PATTERN = re.compile(r"^(?:[A-Z]{3}[0-9]{4}|[A-Z]{3}[0-9][A-Z][0-9]{2})$")


class ParkingError(Exception):
    """Erro esperado de regra de negócio, adequado para exibição ao usuário."""


def normalize_plate(value: str) -> str:
    plate = re.sub(r"[\s-]", "", (value or "").upper())
    if not PLATE_PATTERN.fullmatch(plate):
        raise ParkingError(
            "Placa inválida. Informe uma placa com 7 caracteres no padrão antigo ou Mercosul."
        )
    return plate


def calculate_charge(start: datetime, end: datetime, hourly_rate: Decimal) -> tuple[int, Decimal]:
    seconds = (end - start).total_seconds()
    if seconds < 0:
        raise ParkingError("A data e o horário de saída não podem ser anteriores à entrada.")
    charged_hours = max(1, math.ceil(seconds / 3600))
    return charged_hours, hourly_rate * charged_hours


class ParkingService:
    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB_PATH,
        hourly_rate: Decimal | str | float = Decimal("5.00"),
    ) -> None:
        self.db_path = Path(db_path)
        self.hourly_rate = Decimal(str(hourly_rate))
        if self.hourly_rate <= 0:
            raise ValueError("O valor por hora deve ser maior que zero.")
        self.startup_warnings: list[str] = []
        with connection_scope(self.db_path) as connection:
            self.startup_warnings = initialize_database(connection)

    def _connection(self) -> sqlite3.Connection:
        return connect(self.db_path)

    @staticmethod
    def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def list_vacancies(self, *, free_only: bool = False) -> list[dict[str, Any]]:
        with connection_scope(self.db_path) as connection:
            sql = """
                SELECT v.id, v.codigo, v.setor, v.linha, v.coluna, v.ativa,
                       e.id AS registro_id, e.placa,
                       CASE WHEN e.id IS NULL THEN 'Livre' ELSE 'Ocupada' END AS situacao
                FROM vagas v
                LEFT JOIN estacionamento e
                  ON e.vaga_id = v.id AND e.status = 'Dentro'
                WHERE v.ativa = 1
            """
            if free_only:
                sql += " AND e.id IS NULL"
            sql += " ORDER BY v.setor, v.linha, v.coluna, v.codigo"
            return [dict(row) for row in connection.execute(sql)]

    def list_records(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        with connection_scope(self.db_path) as connection:
            sql = """
                SELECT e.id, e.placa, e.data, e.entrada, e.saida, e.data_saida,
                       e.valor, e.status, e.vaga_id, v.codigo AS vaga
                FROM estacionamento e
                LEFT JOIN vagas v ON v.id = e.vaga_id
                ORDER BY e.id DESC
            """
            params: tuple[Any, ...] = ()
            if limit is not None:
                sql += " LIMIT ?"
                params = (max(1, int(limit)),)
            return [dict(row) for row in connection.execute(sql, params)]

    def list_active_unassigned(self) -> list[dict[str, Any]]:
        with connection_scope(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT id, placa, data, entrada
                FROM estacionamento
                WHERE status = 'Dentro' AND vaga_id IS NULL
                ORDER BY id
                """
            )
            return [dict(row) for row in rows]

    def register_entry(self, plate: str, vacancy_id: int, *, now: datetime | None = None) -> int:
        normalized_plate = normalize_plate(plate)
        if not vacancy_id:
            raise ParkingError("Selecione uma vaga para registrar a entrada.")
        current = now or datetime.now()
        date_value = current.strftime("%Y-%m-%d")
        time_value = current.strftime("%H:%M:%S")

        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT id FROM estacionamento WHERE upper(placa) = ? AND status = 'Dentro'",
                (normalized_plate,),
            ).fetchall()
            if active:
                raise ParkingError("Já existe uma entrada ativa para essa placa.")

            vacancy = connection.execute(
                "SELECT id, ativa FROM vagas WHERE id = ?", (int(vacancy_id),)
            ).fetchone()
            if vacancy is None or not vacancy["ativa"]:
                raise ParkingError("A vaga selecionada não existe ou está desativada.")
            occupied = connection.execute(
                "SELECT id FROM estacionamento WHERE vaga_id = ? AND status = 'Dentro'",
                (int(vacancy_id),),
            ).fetchone()
            if occupied:
                raise ParkingError("Essa vaga já está ocupada por outro veículo.")

            cursor = connection.execute(
                """
                INSERT INTO estacionamento (placa, data, entrada, status, vaga_id)
                VALUES (?, ?, ?, 'Dentro', ?)
                """,
                (normalized_plate, date_value, time_value, int(vacancy_id)),
            )
            connection.commit()
            return int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ParkingError("Não foi possível ocupar a vaga. Atualize a tela e tente novamente.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def register_exit(self, plate: str, *, now: datetime | None = None) -> dict[str, Any]:
        normalized_plate = normalize_plate(plate)
        current = now or datetime.now()
        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                """
                SELECT e.id, e.placa, e.data, e.entrada, e.vaga_id, v.codigo AS vaga
                FROM estacionamento e
                LEFT JOIN vagas v ON v.id = e.vaga_id
                WHERE upper(e.placa) = ? AND e.status = 'Dentro'
                ORDER BY e.id
                """,
                (normalized_plate,),
            ).fetchall()
            if not active:
                raise ParkingError("Não existe veículo com essa placa registrado no estacionamento.")
            if len(active) > 1:
                raise ParkingError(
                    "Há mais de uma entrada ativa para essa placa no banco antigo. "
                    "Revise os registros antes de concluir a saída."
                )

            record = active[0]
            try:
                start = datetime.strptime(
                    f"{record['data']} {record['entrada']}", "%Y-%m-%d %H:%M:%S"
                )
            except (TypeError, ValueError) as exc:
                raise ParkingError("A data ou o horário de entrada desse registro está inválido.") from exc

            charged_hours, amount = calculate_charge(start, current, self.hourly_rate)
            connection.execute(
                """
                UPDATE estacionamento
                SET saida = ?, data_saida = ?, valor = ?, status = 'Fora'
                WHERE id = ? AND status = 'Dentro'
                """,
                (
                    current.strftime("%H:%M:%S"),
                    current.strftime("%Y-%m-%d"),
                    float(amount),
                    record["id"],
                ),
            )
            connection.commit()
            return {
                "id": record["id"],
                "placa": record["placa"],
                "vaga": record["vaga"],
                "horas_cobradas": charged_hours,
                "valor": amount,
            }
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def assign_vacancy(self, record_id: int, vacancy_id: int) -> None:
        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            record = connection.execute(
                "SELECT id, status FROM estacionamento WHERE id = ?", (int(record_id),)
            ).fetchone()
            if record is None or record["status"] != "Dentro":
                raise ParkingError("Somente veículos que ainda estão no pátio podem receber uma vaga.")
            vacancy = connection.execute(
                "SELECT id, ativa FROM vagas WHERE id = ?", (int(vacancy_id),)
            ).fetchone()
            if vacancy is None or not vacancy["ativa"]:
                raise ParkingError("A vaga selecionada não existe ou está desativada.")
            occupied = connection.execute(
                "SELECT id FROM estacionamento WHERE vaga_id = ? AND status = 'Dentro' AND id <> ?",
                (int(vacancy_id), int(record_id)),
            ).fetchone()
            if occupied:
                raise ParkingError("Essa vaga já está ocupada.")
            connection.execute(
                "UPDATE estacionamento SET vaga_id = ? WHERE id = ?",
                (int(vacancy_id), int(record_id)),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ParkingError("Não foi possível vincular essa vaga porque ela já está ocupada.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def update_plate(self, record_id: int, new_plate: str) -> None:
        normalized_plate = normalize_plate(new_plate)
        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            record = connection.execute(
                "SELECT id, status FROM estacionamento WHERE id = ?", (int(record_id),)
            ).fetchone()
            if record is None:
                raise ParkingError("Registro não encontrado.")
            if record["status"] == "Dentro":
                duplicate = connection.execute(
                    """
                    SELECT id FROM estacionamento
                    WHERE upper(placa) = ? AND status = 'Dentro' AND id <> ?
                    """,
                    (normalized_plate, int(record_id)),
                ).fetchone()
                if duplicate:
                    raise ParkingError("Já existe outro veículo ativo com essa placa.")
            connection.execute(
                "UPDATE estacionamento SET placa = ? WHERE id = ?",
                (normalized_plate, int(record_id)),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ParkingError("Já existe uma entrada ativa para essa placa.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def delete_record(self, record_id: int) -> None:
        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            record = connection.execute(
                "SELECT id, status FROM estacionamento WHERE id = ?", (int(record_id),)
            ).fetchone()
            if record is None:
                raise ParkingError("Registro não encontrado.")
            if record["status"] == "Dentro":
                raise ParkingError("Não é possível excluir um veículo que ainda está no pátio. Registre a saída primeiro.")
            connection.execute("DELETE FROM estacionamento WHERE id = ?", (int(record_id),))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_vacancy(self, code: str, sector: str, row: int, column: int) -> int:
        normalized_code = (code or "").strip().upper()
        normalized_sector = (sector or "").strip().upper()
        if not normalized_code or not normalized_sector:
            raise ParkingError("Informe o código da vaga e o setor.")
        if row < 1 or column < 1:
            raise ParkingError("Linha e coluna devem ser números maiores que zero.")
        with connection_scope(self.db_path) as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO vagas (codigo, setor, linha, coluna)
                    VALUES (?, ?, ?, ?)
                    """,
                    (normalized_code, normalized_sector, row, column),
                )
                return int(cursor.lastrowid)
            except sqlite3.IntegrityError as exc:
                raise ParkingError("Já existe uma vaga com esse código ou posição nesse setor.") from exc

    def set_vacancy_active(self, vacancy_id: int, active: bool) -> None:
        with connection_scope(self.db_path) as connection:
            vacancy = connection.execute(
                "SELECT id FROM vagas WHERE id = ?", (int(vacancy_id),)
            ).fetchone()
            if vacancy is None:
                raise ParkingError("Vaga não encontrada.")
            if not active:
                occupied = connection.execute(
                    "SELECT id FROM estacionamento WHERE vaga_id = ? AND status = 'Dentro'",
                    (int(vacancy_id),),
                ).fetchone()
                if occupied:
                    raise ParkingError("Não é possível desativar uma vaga ocupada.")
            connection.execute(
                "UPDATE vagas SET ativa = ? WHERE id = ?",
                (1 if active else 0, int(vacancy_id)),
            )
