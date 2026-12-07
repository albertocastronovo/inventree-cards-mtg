/**
 * Types and calls for the plugin API (/plugin/cards-mtg/...).
 */
import type { InvenTreePluginContext } from '@inventreedb/ui';

export const SLUG = 'cards-mtg';
export const BASE = `/plugin/${SLUG}`;

export type Choice = { value: string; label: string };

export type LocationRef = {
  pk: number;
  name: string;
  pathstring: string;
};

export type Price = {
  value: string;
  currency: string;
  metric: string;
  source: string;
  guide_date: string | null;
  /** Not the configured metric, or not from the Cardmarket price guide */
  fallback: boolean;
};

export type Status = {
  version: string;
  setup: { ok: boolean; root_category?: number; cards_category?: number; sealed_category?: number };
  prices: {
    available: boolean;
    created_at: string | null;
    fetched_at: string | null;
    products: number;
    sealed_products: number;
    metric: string;
    metric_label: string;
    currency: string;
  };
  defaults: {
    location: LocationRef | null;
    condition: string;
    language: string;
    merge_on_move: boolean;
  };
  choices: { conditions: Choice[]; languages: Choice[]; finishes: Choice[] };
  permissions: {
    is_staff: boolean;
    can_register: boolean;
    can_move: boolean;
    can_view_stock: boolean;
  };
};

export type CardImage = { small: string | null; normal: string | null; large: string | null };

export type Printing = {
  id: string;
  name: string;
  set: string;
  set_name: string;
  set_type: string;
  set_icon: string;
  collector_number: string;
  rarity: string;
  released_at: string;
  lang: string;
  finishes: string[];
  promo: boolean;
  full_art: boolean;
  frame_effects: string[];
  border_color: string;
  artist: string;
  type_line: string;
  mana_cost: string;
  oracle_text: string;
  images: CardImage[];
  scryfall_uri: string;
  cardmarket_id: number | null;
  cardmarket_uri: string;
  prices: Record<string, Price | null>;
  owned: Record<string, number>;
};

export type PrintsResponse = {
  name: string;
  oracle_id: string;
  prices_available: boolean;
  guide_date: string | null;
  prints: Printing[];
};

export type PartSummary = {
  pk: number;
  name: string;
  IPN: string | null;
  thumbnail: string | null;
  image: string | null;
  kind: string | null;
  price: Price | null;
};

export type Registration = {
  part: PartSummary;
  oracle?: PartSummary;
  stock_item: { pk: number; quantity: number; batch: string; location: LocationRef };
  created_part: boolean;
  created_stock_item: boolean;
  price: Price | null;
};

export type SealedProduct = {
  id_product: number;
  name: string;
  category_name: string;
  id_expansion: number | null;
  date_added: string | null;
  price: Price | null;
  owned: number;
  url: string;
};

export type StockRow = {
  pk: number;
  quantity: number;
  batch: string;
  condition: string;
  language: string;
  location: LocationRef | null;
  part: {
    pk: number;
    name: string;
    IPN: string | null;
    thumbnail: string | null;
    image: string | null;
    kind: string;
    card_name: string;
    set: string;
    set_name: string;
    collector_number: string;
    rarity: string;
    finish: string;
    scryfall_id: string;
    cardmarket_id: number | null;
  };
  unit_price: string | null;
  currency: string;
};

export type StockTotals = { items: number; quantity: number; value: string; currency: string };

export type StockResponse = { count: number; totals: StockTotals; results: StockRow[] };

export type StockQuery = {
  location?: number | null;
  cascade?: boolean;
  exclude_location?: number | null;
  kind?: string | null;
  finish?: string | null;
  search?: string;
  ordering?: string;
  limit?: number;
  offset?: number;
};

export type MoveResult = { moved: number; quantity: string; merged: number; location: LocationRef };

/** Remove empty values from query parameters. */
function clean(params: Record<string, any>): Record<string, any> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
  );
}

export const api = {
  status: (ctx: InvenTreePluginContext) =>
    ctx.api.get<Status>(`${BASE}/status/`).then((r) => r.data),

  setup: (ctx: InvenTreePluginContext) => ctx.api.post(`${BASE}/setup/`, {}).then((r) => r.data),

  refreshPrices: (ctx: InvenTreePluginContext, force = false) =>
    ctx.api.post(`${BASE}/prices/refresh/`, { force }).then((r) => r.data),

  autocomplete: (ctx: InvenTreePluginContext, q: string, signal?: AbortSignal) =>
    ctx.api
      .get<{ names: string[] }>(`${BASE}/scryfall/autocomplete/`, { params: { q }, signal })
      .then((r) => r.data.names),

  fuzzy: (ctx: InvenTreePluginContext, q: string) =>
    ctx.api
      .get<{ name: string | null }>(`${BASE}/scryfall/fuzzy/`, { params: { q } })
      .then((r) => r.data.name),

  prints: (ctx: InvenTreePluginContext, name: string) =>
    ctx.api
      .get<PrintsResponse>(`${BASE}/scryfall/prints/`, { params: { name } })
      .then((r) => r.data),

  registerCard: (ctx: InvenTreePluginContext, data: Record<string, any>) =>
    ctx.api.post<Registration>(`${BASE}/cards/register/`, clean(data)).then((r) => r.data),

  searchSealed: (ctx: InvenTreePluginContext, q: string, signal?: AbortSignal) =>
    ctx.api
      .get<{ available: boolean; results: SealedProduct[] }>(`${BASE}/sealed/search/`, {
        params: { q },
        signal
      })
      .then((r) => r.data),

  registerSealed: (ctx: InvenTreePluginContext, data: Record<string, any>) =>
    ctx.api.post<Registration>(`${BASE}/sealed/register/`, clean(data)).then((r) => r.data),

  stock: (ctx: InvenTreePluginContext, query: StockQuery, signal?: AbortSignal) =>
    ctx.api
      .get<StockResponse>(`${BASE}/stock/`, { params: clean(query), signal })
      .then((r) => r.data),

  move: (
    ctx: InvenTreePluginContext,
    data: {
      items: { pk: number; quantity: number }[];
      location: number;
      notes?: string;
      merge?: boolean;
    }
  ) => ctx.api.post<MoveResult>(`${BASE}/stock/move/`, data).then((r) => r.data),

  location: (ctx: InvenTreePluginContext, pk: number) =>
    ctx.api.get(`/api/stock/location/${pk}/`).then((r) => toLocationRef(r.data)),

  searchLocations: (ctx: InvenTreePluginContext, search: string, signal?: AbortSignal) =>
    ctx.api
      .get('/api/stock/location/', { params: clean({ search, limit: 30 }), signal })
      .then((r) => {
        const results: any[] = Array.isArray(r.data) ? r.data : (r.data?.results ?? []);
        return results.map((l) => ({ ...toLocationRef(l), structural: !!l.structural }));
      })
};

export function toLocationRef(data: any): LocationRef {
  return { pk: data.pk, name: data.name, pathstring: data.pathstring || data.name };
}

/** A readable message from an API error (DRF field errors, {error}, {detail}). */
export function errorMessage(error: any): string {
  if (error?.name === 'CanceledError') return '';

  const data = error?.response?.data;

  if (!data) return error?.message || 'Request failed';
  if (typeof data === 'string') return data.slice(0, 300);
  if (data.error) return String(data.error);
  if (data.detail) return String(data.detail);

  const parts: string[] = [];

  const walk = (value: any, prefix: string) => {
    if (Array.isArray(value)) {
      value.forEach((v) => (typeof v === 'object' && v ? walk(v, prefix) : parts.push(prefix + v)));
    } else if (value && typeof value === 'object') {
      Object.entries(value).forEach(([k, v]) =>
        walk(v, k === 'non_field_errors' || k === 'error' ? prefix : `${prefix}${k}: `)
      );
    } else if (value !== undefined && value !== null) {
      parts.push(prefix + value);
    }
  };

  walk(data, '');
  return parts.join('\n') || `Request failed (${error?.response?.status})`;
}

export function isCancel(error: any): boolean {
  return error?.name === 'CanceledError' || error?.code === 'ERR_CANCELED';
}

/** Read a numeric query string parameter of the current page. */
export function queryParam(name: string): number | null {
  const value = new URLSearchParams(window.location.search).get(name);
  const pk = value ? Number.parseInt(value, 10) : Number.NaN;
  return Number.isFinite(pk) && pk > 0 ? pk : null;
}

/** UI paths (inside the /web router). */
export const paths = {
  add: (location?: number | null) => `/plugin/${SLUG}/add${location ? `?location=${location}` : ''}`,
  move: (params: { from?: number | null; to?: number | null } = {}) => {
    const query = new URLSearchParams();
    if (params.from) query.set('from', String(params.from));
    if (params.to) query.set('to', String(params.to));
    const text = query.toString();
    return `/plugin/${SLUG}/move${text ? `?${text}` : ''}`;
  },
  part: (pk: number) => `/part/${pk}/`,
  stockItem: (pk: number) => `/stock/item/${pk}/`,
  location: (pk: number) => `/stock/location/${pk}/`
};
