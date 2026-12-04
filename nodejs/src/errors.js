"use strict";

class KdklError extends Error {
  constructor(mensagem, opcoes = {}) {
    super(mensagem, opcoes.cause ? { cause: opcoes.cause } : undefined);
    this.name = new.target.name;
    this.status = opcoes.status ?? null;
    this.code = opcoes.code ?? null;
    this.details = opcoes.details ?? null;
    this.requestId = opcoes.requestId ?? null;
  }
}

class KdklHttpError extends KdklError {}
class KdklConnectionError extends KdklError {}
class KdklTimeoutError extends KdklConnectionError {}
class KdklValidationError extends KdklError {}

module.exports = {
  KdklError,
  KdklHttpError,
  KdklConnectionError,
  KdklTimeoutError,
  KdklValidationError,
};
