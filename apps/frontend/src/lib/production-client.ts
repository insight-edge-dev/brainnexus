/**
 * Client for the Batch 9 lane 3 production-run API (/sandbox/v1/production/runs), built in parallel with it.
 *
 * TODO-regen: the shapes below are this lane's ASSUMED contract (stated in the B9-5 report), not generated types.
 * Replace them with the generated ones once main regenerates packages/contracts/openapi.json; until then the UI reads
 * them tolerantly (unknown/absent fields show "Not reported") and the whole page is disabled with its reason while the
 * endpoint answers a plain 404/405 (route absent).
 */
import { optionalGet, type Optional } from "./optional";
import { sandboxPost } from "./sandbox-client";

export const PRODUCTION_SCENARIOS = ["whatsapp", "shorts", "longform", "static", "carousel"] as const;
export type ProductionScenario = (typeof PRODUCTION_SCENARIOS)[number];

export interface ProductionRunCreate {
  brand_id: string;
  scenario: ProductionScenario;
  topic?: string | null;
}

export interface ProductionStage {
  stage: string;
  status: string;
  reason?: string | null;
}

export interface ProductionAsset {
  asset_sha256: string;
  mime_type: string;
  role?: string | null;
  label?: string | null;
}

export interface ProductionRun {
  run_id: string;
  brand_id?: string | null;
  scenario?: string | null;
  status: string;
  created_at?: string | null;
  execution_id?: string | null;
  stages?: ProductionStage[];
  assets?: ProductionAsset[];
  holds?: string[];
  real_provider_calls?: number | null;
  publish?: string | null;
  synthetic?: boolean;
}

export interface ProductionRunList {
  items: ProductionRun[];
}

export const productionApi = {
  list: (brandId: string): Promise<Optional<ProductionRunList>> =>
    optionalGet<ProductionRunList>(`production/runs?brand_id=${encodeURIComponent(brandId)}`, "production run"),
  start: (body: ProductionRunCreate, key: string) => sandboxPost<ProductionRun>("production/runs", body, key),
};
