-- =====================================================================
-- Almadan 108 maddelik denetim sürümü (fix/almadan-108-audit) — release migration
-- Tekrar çalıştırılabilir (idempotent). Supabase SQL Editor'e olduğu gibi
-- yapıştırılabilir. Veri SİLMEZ, mevcut sütunları DEĞİŞTİRMEZ.
--
-- Not: Bu daldaki yeni özellikler (ürün oylama #102, mağaza istekleri #106,
-- bülten/abonelikten çıkma #86, B2B anahtar kotası #79, aktüel katalog #97,
-- feed teklifleri #98) verilerini app_state.data JSON kaydında tutar —
-- yeni tablo gerektirmez. Bu dosya:
--   1) app_state'in var olduğunu garanti eder (yeni özelliklerin tek bağımlılığı),
--   2) kodun okuduğu ama hiçbir migration'da tanımlı olmayan iki tabloyu
--      (editorial_picks, b2b_products) oluşturur — kod bunlar yokken hata
--      vermiyor ama özellikler sessizce çalışmıyordu,
--   3) sonunda doğrulama sorguları içerir.
-- =====================================================================

-- 1) app_state (supabase.sql ile aynı tanım)
CREATE TABLE IF NOT EXISTS public.app_state (
  id         text PRIMARY KEY,
  data       jsonb NOT NULL DEFAULT '{"products":[],"notifications":[]}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.app_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.app_state FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.app_state TO service_role;

-- 2a) editorial_picks — main.py editorial_picks() okur:
--     select=title,source,url,image_url,price,note,created_at
CREATE TABLE IF NOT EXISTS public.editorial_picks (
  id         bigserial PRIMARY KEY,
  title      text NOT NULL,
  source     text,
  url        text NOT NULL,
  image_url  text,
  price      numeric(12,2),
  note       text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_editorial_picks_created ON public.editorial_picks (created_at DESC);
ALTER TABLE public.editorial_picks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.editorial_picks FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.editorial_picks TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.editorial_picks_id_seq TO service_role;

-- 2b) b2b_products — app/api/v1/endpoints/products.py okur (ref_code / barcode)
--     ve yazar (aşağıdaki sütunlar).
CREATE TABLE IF NOT EXISTS public.b2b_products (
  id                 bigserial PRIMARY KEY,
  ref_code           text,
  barcode            text,
  product_name       text,
  brand              text,
  category           text,
  image_url          text,
  fabric_composition text,
  care_instructions  text,
  price              numeric(12,2),
  product_url        text,
  created_at         timestamptz NOT NULL DEFAULT now()
);
-- Var olan tabloda eksik sütun varsa ekle
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS ref_code           text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS barcode            text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS product_name       text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS brand              text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS category           text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS image_url          text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS fabric_composition text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS care_instructions  text;
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS price              numeric(12,2);
ALTER TABLE public.b2b_products ADD COLUMN IF NOT EXISTS product_url        text;
CREATE INDEX IF NOT EXISTS idx_b2b_products_ref     ON public.b2b_products (ref_code);
CREATE INDEX IF NOT EXISTS idx_b2b_products_barcode ON public.b2b_products (barcode);
ALTER TABLE public.b2b_products ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.b2b_products FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.b2b_products TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.b2b_products_id_seq TO service_role;

-- 3) Doğrulama — çalıştırdıktan sonra hepsi 't' / beklenen değer olmalı
SELECT
  to_regclass('public.app_state')       IS NOT NULL AS app_state_ok,
  to_regclass('public.editorial_picks') IS NOT NULL AS editorial_picks_ok,
  to_regclass('public.b2b_products')    IS NOT NULL AS b2b_products_ok,
  to_regclass('public.price_history')   IS NOT NULL AS price_history_ok,   -- 002
  to_regclass('public.product_cache')   IS NOT NULL AS product_cache_ok,   -- 001
  to_regclass('public.api_keys')        IS NOT NULL AS api_keys_ok,        -- 016
  to_regclass('public.vocabulary')      IS NOT NULL AS vocabulary_ok;      -- supabase_vocabulary_migration.sql

-- app_state tek JSON satırı: yeni özellik anahtarları eklendikçe büyür.
-- 5 MB'ı geçerse ayrı tablolara taşımayı planla.
SELECT id, pg_size_pretty(pg_column_size(data)::bigint) AS data_size
FROM public.app_state;
