"use strict";

const { KdklClient } = require("../src");

async function main() {
  const cliente = new KdklClient({
    baseUrl: process.env.KDKL_API_URL || "http://127.0.0.1:8787",
    apiKey: process.env.KDKL_API_KEY,
  });

  const resultado = await cliente.tocar(603, "movie", {
    audio: "dublado",
    verificar: false,
  });

  console.log(resultado.titulo || "Matrix");
  for (const servidor of resultado.servidores) {
    console.log(
      servidor.nome + " | " + (servidor.qualidade || "qualidade n/d") +
      " | " + (servidor.audio || "audio n/d") + " | " + servidor.url
    );
  }
}

main().catch((erro) => {
  console.error(erro.message);
  process.exitCode = 1;
});
