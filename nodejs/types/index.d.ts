export type TipoConteudo = "movie" | "tv";
export type Audio = "dublado" | "nacional" | "legendado" | "original";
export type Provedores = string | readonly string[];
export type ValorConsulta = string | number | boolean | null | undefined | readonly (string | number)[];
export type Resposta = Record<string, any>;

export interface AbortSignalLike {
  readonly aborted: boolean;
  readonly reason?: unknown;
  addEventListener(tipo: "abort", ouvinte: () => void, opcoes?: { once?: boolean }): void;
  removeEventListener(tipo: "abort", ouvinte: () => void): void;
}

export interface FetchLike {
  (entrada: string, init?: Record<string, any>): Promise<{
    ok: boolean;
    status: number;
    text(): Promise<string>;
  }>;
}

export interface KdklClientOptions {
  baseUrl?: string;
  apiKey?: string;
  timeout?: number;
  fetch?: FetchLike;
}

export interface RequestOptions {
  query?: Record<string, ValorConsulta>;
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignalLike;
  timeout?: number;
}

export interface Faixa {
  provedor: string;
  url: string;
  qualidade?: number | null;
  audio?: string | null;
  audio_rotulo?: string | null;
  [campo: string]: unknown;
}

export interface Servidor {
  nome: string;
  principal: boolean;
  url: string;
  qualidade?: number | null;
  audio?: string | null;
  audio_rotulo?: string | null;
  audios?: unknown[];
  pontuacao?: number | null;
  verificacao?: Record<string, unknown> | null;
  legendas?: unknown[];
  cabecalhos?: Record<string, string>;
  [campo: string]: unknown;
}

export interface ResultadoReproducao {
  id?: string;
  tmdb_id?: number | null;
  tipo?: string;
  titulo?: string;
  ano?: number | null;
  faixas: Faixa[];
  recomendada?: Faixa | null;
  servidores: Servidor[];
  servidor_principal: Servidor | null;
  [campo: string]: unknown;
}

export interface OpcoesBusca {
  limite?: number;
  provedores?: Provedores;
  tmdb?: boolean;
}

export interface OpcoesTitulo {
  temporada?: number;
  provedores?: Provedores;
  episodios?: boolean;
  tmdb?: boolean;
}

export interface OpcoesTituloPorRef {
  temporada?: number;
  episodio?: number;
}

export interface OpcoesReproducao {
  temporada?: number;
  episodio?: number;
  qualidade?: number;
  audio?: Audio;
  provedores?: Provedores;
  verificar?: boolean;
  limite?: number;
}

export interface OpcoesComparacao {
  temporada?: number;
  episodio?: number;
  provedores?: Provedores;
  audio?: Audio;
  verificar?: boolean;
}

export interface OpcoesFavoritos {
  tipo?: TipoConteudo;
  limite?: number;
}

export interface OpcoesHistorico {
  tipo?: TipoConteudo;
  limite?: number;
}

export interface OpcoesDisponibilidade {
  ids?: string | readonly string[];
  tipo?: TipoConteudo;
  temporada?: number;
  limite?: number;
}

export interface OpcoesLacunas {
  tipo?: TipoConteudo;
  limite?: number;
  temporada?: number;
}

export interface OpcoesVinculos {
  q?: string;
  consulta?: string;
  tipo?: TipoConteudo;
  limite?: number;
}

export interface OpcoesSugestao {
  tmdbId?: number;
  tmdb_id?: number;
  tipo?: TipoConteudo;
  provedores?: Provedores;
  limite?: number;
}

export interface OpcoesSincronizacao {
  incluirExemplos?: boolean;
  incluir_exemplos?: boolean;
}

export interface OpcoesBuscaV2 {
  limit?: number;
  limite?: number;
  cursor?: string;
  type?: TipoConteudo;
  include?: string;
}

export interface OpcoesMidiaV2 {
  season?: number;
  include?: string;
}

export interface OpcoesPlaybackV2 {
  season?: number;
  episode?: number;
  quality?: number;
  qualidade?: number;
  audio?: Audio;
}

export interface Favorito {
  tmdb_id: number;
  tipo?: TipoConteudo;
  titulo?: string;
  ano?: number;
  poster?: string;
  [campo: string]: unknown;
}

export interface Progresso {
  tmdb_id: number;
  tipo?: TipoConteudo;
  temporada?: number;
  episodio?: number;
  posicao?: number;
  segundos?: number;
  duracao?: number;
  provedor?: string;
  ref?: unknown;
  titulo?: string;
  ano?: number;
  poster?: string;
  concluido?: boolean;
  enviar?: boolean;
  [campo: string]: unknown;
}

export interface Vinculo {
  tmdb_id: number;
  tipo?: TipoConteudo;
  provedor: string;
  ref: string;
  temporada?: number;
  confianca?: number;
  verificado?: boolean;
  fonte?: string;
  [campo: string]: unknown;
}

export class KdklError extends Error {
  constructor(mensagem: string, opcoes?: { cause?: unknown; status?: number | null; code?: string | null; details?: unknown; requestId?: string | null });
  status: number | null;
  code: string | null;
  details: unknown;
  requestId: string | null;
}

export class KdklHttpError extends KdklError {
  status: number;
}

export class KdklConnectionError extends KdklError {}
export class KdklTimeoutError extends KdklConnectionError {}
export class KdklValidationError extends KdklError {}

export class KdklClient {
  constructor(opcoes?: KdklClientOptions | string);
  baseUrl: string;
  apiKey: string | null;
  timeout: number;
  request(metodo: string, caminho: string, opcoes?: RequestOptions): Promise<Resposta>;
  saude(provedores?: Provedores): Promise<Resposta>;
  saudeReproducao(limite?: number): Promise<Resposta>;
  provedores(): Promise<Resposta>;
  estatisticas(): Promise<Resposta>;
  buscar(consulta: string, opcoes?: OpcoesBusca): Promise<Resposta>;
  titulo(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesTitulo): Promise<Resposta>;
  tituloPorRef(provedor: string, referencia: string | number | { id?: string | number; ref?: string | number }, opcoes?: OpcoesTituloPorRef): Promise<Resposta>;
  tocar(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesReproducao): Promise<ResultadoReproducao>;
  tocarPorRef(provedor: string, referencia: string | number | { id?: string | number; ref?: string | number }, opcoes?: Omit<OpcoesReproducao, "provedores" | "limite">): Promise<ResultadoReproducao>;
  servidores(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesReproducao): Promise<Servidor[]>;
  servidorPrincipal(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesReproducao): Promise<Servidor | null>;
  comparar(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesComparacao): Promise<Resposta>;
  saudeV2(): Promise<Resposta>;
  buscarV2(consulta: string, opcoes?: OpcoesBuscaV2): Promise<Resposta>;
  midiaV2(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesMidiaV2): Promise<Resposta>;
  playbackV2(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesPlaybackV2): Promise<Resposta>;
  resolverV2(tmdbId: number, tipo?: TipoConteudo, opcoes?: OpcoesPlaybackV2): Promise<Resposta>;
  openapiV2(): Promise<Resposta>;
  preferencias(): Promise<Resposta>;
  salvarPreferencias(preferencias: Record<string, unknown>): Promise<Resposta>;
  redefinirPreferencias(): Promise<Resposta>;
  listarFavoritos(opcoes?: OpcoesFavoritos): Promise<Resposta>;
  adicionarFavorito(favorito: Favorito | Record<string, unknown>): Promise<Resposta>;
  removerFavorito(chave: string | number): Promise<Resposta>;
  continuar(opcoes?: OpcoesHistorico): Promise<Resposta>;
  historico(opcoes?: OpcoesHistorico): Promise<Resposta>;
  registrarProgresso(progresso: Progresso | Record<string, unknown>): Promise<Resposta>;
  sincronizarHistorico(): Promise<Resposta>;
  removerHistorico(chave: string | number): Promise<Resposta>;
  disponibilidade(opcoes?: OpcoesDisponibilidade): Promise<Resposta>;
  lacunas(opcoes?: OpcoesLacunas): Promise<Resposta>;
  vinculos(opcoes?: OpcoesVinculos): Promise<Resposta>;
  sugerirVinculos(opcoes?: OpcoesSugestao): Promise<Resposta>;
  criarVinculo(vinculo: Vinculo | Record<string, unknown>): Promise<Resposta>;
  sincronizarVinculos(opcoes?: OpcoesSincronizacao): Promise<Resposta>;
  identidade(tipo: TipoConteudo, tmdbId: number): Promise<Resposta>;
  conflitos(): Promise<Resposta>;
  sondar(url: string): Promise<Resposta>;
  backup(): Promise<Resposta>;
}
