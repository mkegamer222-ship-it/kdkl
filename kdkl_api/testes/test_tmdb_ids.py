"""Offline tests for IMDb/TMDB lookup using mocked TMDB responses."""

from __future__ import annotations

import unittest
from unittest.mock import Mock

from ..config import Configuracao
from ..erros import ErroNaoEncontrado, ErroValidacao
from ..tmdb.cliente import ClienteTMDB


class TestIdentificadoresTMDB(unittest.TestCase):
    def test_imdb_find_movie_and_tv(self):
        client = ClienteTMDB(Configuracao(tmdb_chave="fake-key"))
        client.requisitar = Mock(return_value={
            "movie_results": [{"id": 603}],
            "tv_results": [],
        })
        self.assertEqual(
            client.buscar_por_imdb("tt0133093"),
            {"tmdb_id": 603, "tipo": "movie", "imdb_id": "tt0133093"},
        )
        client.requisitar.assert_called_once_with(
            "find/tt0133093", {"external_source": "imdb_id"},
        )

    def test_imdb_lookup_type_disambiguates(self):
        client = ClienteTMDB(Configuracao(tmdb_chave="fake-key"))
        client.requisitar = Mock(return_value={
            "movie_results": [{"id": 603}],
            "tv_results": [{"id": 1622}],
        })
        with self.assertRaises(ErroValidacao):
            client.buscar_por_imdb("tt1234567")
        self.assertEqual(client.buscar_por_imdb("tt1234567", "tv")["tmdb_id"], 1622)

    def test_imdb_missing_and_invalid(self):
        client = ClienteTMDB(Configuracao(tmdb_chave="fake-key"))
        client.requisitar = Mock(return_value={"movie_results": [], "tv_results": []})
        with self.assertRaises(ErroNaoEncontrado):
            client.buscar_por_imdb("tt1234567")
        with self.assertRaises(ErroValidacao):
            client.buscar_por_imdb("not-an-imdb-id")

    def test_external_ids_for_movie_and_series(self):
        client = ClienteTMDB(Configuracao(tmdb_chave="fake-key"))
        client.requisitar = Mock(side_effect=[
            {"imdb_id": "tt0133093"},
            {"imdb_id": "tt0460681", "tvdb_id": 789},
        ])
        self.assertEqual(
            client.identificadores_externos(603, "movie"),
            {"imdb_id": "tt0133093", "wikidata_id": None},
        )
        self.assertEqual(
            client.identificadores_externos(1622, "tv"),
            {"imdb_id": "tt0460681", "tvdb_id": 789, "wikidata_id": None},
        )


if __name__ == "__main__":
    unittest.main()
