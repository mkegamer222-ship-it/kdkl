"use strict";

const { KdklValidationError } = require("./errors");

function valorDeConsulta(valor) {
  if (valor === undefined || valor === null || valor === "") return null;
  if (Array.isArray(valor)) {
    const partes = valor
      .map((item) => (item === undefined || item === null ? "" : String(item).trim()))
      .filter(Boolean);
    return partes.length ? partes.join(",") : null;
  }
  if (typeof valor === "boolean") return valor ? "1" : "0";
  return String(valor);
}

function montarConsulta(parametros = {}) {
  if (parametros === null || typeof parametros !== "object" || Array.isArray(parametros)) {
    throw new KdklValidationError("parametros da consulta invalidos");
  }
  const busca = new URLSearchParams();
  for (const [chave, valor] of Object.entries(parametros)) {
    if (valor && typeof valor === "object" && !Array.isArray(valor) && !(valor instanceof Date)) {
      throw new KdklValidationError("valor invalido na consulta: " + chave);
    }
    const texto = valorDeConsulta(valor);
    if (texto !== null) busca.set(chave, texto);
  }
  return busca.toString();
}

function parteDoCaminho(valor, nome = "valor") {
  if (valor === undefined || valor === null || String(valor).trim() === "") {
    throw new KdklValidationError(`informe ${nome}`);
  }
  return encodeURIComponent(String(valor));
}

module.exports = { montarConsulta, parteDoCaminho };
