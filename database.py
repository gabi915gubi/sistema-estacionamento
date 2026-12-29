"""Camada de persistência do Sistema de Estacionamento."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


DEFAULT_DB_PATH = Path(__file__).resolve().with_name("estacionamento.db")


def connect(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Abre uma conexão SQLite com chaves estrangeiras e timeout habilitados."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def connection_scope(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Abre uma conexão e garante commit/rollback e fechamento ao sair do bloco.

    O gerenciador de contexto nativo do sqlite3.Connection controla a transação,
    mas não fecha a conexão. Este escopo também fecha o arquivo do banco, o que
    é especialmente importante no Windows.
    """
    connection = connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def initialize_database(
    connection: sqlite3.Connection,
    *,
    seed_default_spaces: bool = True,
) -> list[str]:
    """Cria o esquema atual e migra a tabela antiga sem apagar registros.

    Retorna avisos que devem ser apresentados ao operador, caso existam.
    """
    warnings: list[str] = []

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS vagas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT NOT NULL UNIQUE COLLATE NOCASE,
            setor TEXT NOT NULL,
            linha INTEGER NOT NULL CHECK (linha > 0),
            coluna INTEGER NOT NULL CHECK (coluna > 0),
            ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0, 1)),
            criada_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (setor, linha, coluna)
        )
        """
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS estacionamento (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            placa TEXT,
            data TEXT,
            entrada TEXT,
            saida TEXT,
            valor REAL,
            status TEXT,
            data_saida TEXT,
            vaga_id INTEGER REFERENCES vagas(id)
        )
        """
    )

    # Migração aditiva: a estrutura antiga continua reconhecida e seus dados ficam intactos.
    columns = _table_columns(connection, "estacionamento")
    if "data_saida" not in columns:
        connection.execute("ALTER TABLE estacionamento ADD COLUMN data_saida TEXT")
    if "vaga_id" not in columns:
        connection.execute(
            "ALTER TABLE estacionamento ADD COLUMN vaga_id INTEGER REFERENCES vagas(id)"
        )

    connection.execute(
        "UPDATE estacionamento SET status = 'Dentro' "
        "WHERE lower(trim(coalesce(status, ''))) = 'dentro'"
    )
    connection.execute(
        "UPDATE estacionamento SET status = 'Fora' "
        "WHERE lower(trim(coalesce(status, ''))) = 'fora'"
    )

    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_estacionamento_placa "
        "ON estacionamento(placa)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_estacionamento_status "
        "ON estacionamento(status)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_estacionamento_vaga_status "
        "ON estacionamento(vaga_id, status)"
    )

    # Uma vaga só pode estar vinculada a um veículo ativo por vez.
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_vaga_ocupada_uma_vez
        ON estacionamento(vaga_id)
        WHERE status = 'Dentro' AND vaga_id IS NOT NULL
        """
    )

    duplicate_plates = connection.execute(
        """
        SELECT upper(trim(placa)) AS placa_normalizada, COUNT(*) AS quantidade
        FROM estacionamento
        WHERE status = 'Dentro' AND trim(coalesce(placa, '')) <> ''
        GROUP BY upper(trim(placa))
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    if duplicate_plates:
        plates = ", ".join(row["placa_normalizada"] for row in duplicate_plates)
        warnings.append(
            "Foram encontrados veículos com mais de uma entrada ativa "
            f"({plates}). Confira esses registros antes de registrar novas saídas."
        )
    else:
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_placa_ativa_uma_vez
            ON estacionamento(placa)
            WHERE status = 'Dentro' AND placa IS NOT NULL
            """
        )

    if seed_default_spaces:
        count = connection.execute("SELECT COUNT(*) FROM vagas").fetchone()[0]
        if count == 0:
            # Estrutura inicial demonstrativa, editável pela tela de administração de vagas.
            for setor, prefix in (("A", "A"), ("B", "B")):
                for position in range(1, 11):
                    linha = 1 if position <= 5 else 2
                    coluna = position if position <= 5 else position - 5
                    codigo = f"{prefix}-{position:02d}"
                    connection.execute(
                        """
                        INSERT INTO vagas (codigo, setor, linha, coluna)
                        VALUES (?, ?, ?, ?)
                        """,
                        (codigo, setor, linha, coluna),
                    )

    connection.commit()
    return warnings
