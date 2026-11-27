-- Kategori ve teslimat suresi (Akakce paritesi)
ALTER TABLE products ADD COLUMN category TEXT;
ALTER TABLE price_observations ADD COLUMN delivery_days INTEGER;