\set ON_ERROR_STOP on
\set reader_password ''
\getenv reader_password ENTERPRISE_DB_READER_PASSWORD

BEGIN;
CREATE SCHEMA IF NOT EXISTS enterprise_demo;

CREATE TABLE IF NOT EXISTS enterprise_demo.customers (
    customer_id text PRIMARY KEY,
    customer_name text NOT NULL,
    region text NOT NULL,
    tier text NOT NULL CHECK (tier IN ('战略', '重点', '普通')),
    created_date date NOT NULL
);

CREATE TABLE IF NOT EXISTS enterprise_demo.products (
    product_id text PRIMARY KEY,
    product_name text NOT NULL,
    category text NOT NULL CHECK (category IN ('服务器', '存储', '网络')),
    unit_price_cents integer NOT NULL CHECK (unit_price_cents >= 0),
    active boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS enterprise_demo.sales_orders (
    order_id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES enterprise_demo.customers (customer_id),
    product_id text NOT NULL REFERENCES enterprise_demo.products (product_id),
    order_date date NOT NULL,
    region text NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price_cents integer NOT NULL CHECK (unit_price_cents >= 0),
    status text NOT NULL CHECK (status IN ('completed', 'cancelled', 'returned'))
);

CREATE TABLE IF NOT EXISTS enterprise_demo.inventory_snapshots (
    snapshot_date date NOT NULL,
    warehouse text NOT NULL,
    product_id text NOT NULL REFERENCES enterprise_demo.products (product_id),
    on_hand integer NOT NULL CHECK (on_hand >= 0),
    reserved integer NOT NULL CHECK (reserved >= 0),
    safety_stock integer NOT NULL CHECK (safety_stock >= 0),
    PRIMARY KEY (snapshot_date, warehouse, product_id)
);

CREATE TABLE IF NOT EXISTS enterprise_demo.support_tickets (
    ticket_id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES enterprise_demo.customers (customer_id),
    opened_date date NOT NULL,
    region text NOT NULL,
    category text NOT NULL CHECK (category IN ('故障', '咨询', '变更', '投诉')),
    priority text NOT NULL CHECK (priority IN ('high', 'medium', 'low')),
    status text NOT NULL CHECK (status IN ('open', 'pending', 'resolved')),
    first_response_hours numeric(8, 2) NOT NULL,
    resolution_hours numeric(8, 2)
);

INSERT INTO enterprise_demo.customers (customer_id, customer_name, region, tier, created_date) VALUES
    ('C001', '华东科技', '华东', '战略', '2025-01-15'),
    ('C002', '华南制造', '华南', '重点', '2025-02-20'),
    ('C003', '华北能源', '华北', '普通', '2025-03-10'),
    ('C004', '西南物流', '西南', '重点', '2025-04-05'),
    ('C005', '华东零售', '华东', '普通', '2025-05-01'),
    ('C006', '华南医疗', '华南', '战略', '2025-06-12'),
    ('C007', '华北金融', '华北', '重点', '2025-07-18'),
    ('C008', '西南教育', '西南', '普通', '2025-08-22'),
    ('C009', '华东交通', '华东', '重点', '2025-09-09'),
    ('C010', '华南互联网', '华南', '普通', '2025-10-01'),
    ('C011', '华北智造', '华北', '战略', '2025-11-11'),
    ('C012', '西南政企', '西南', '普通', '2025-12-01')
ON CONFLICT (customer_id) DO UPDATE SET
    customer_name = EXCLUDED.customer_name, region = EXCLUDED.region,
    tier = EXCLUDED.tier, created_date = EXCLUDED.created_date;

INSERT INTO enterprise_demo.products (product_id, product_name, category, unit_price_cents, active) VALUES
    ('P001', '青禾A100服务器', '服务器', 120000, true),
    ('P002', '青禾B200服务器', '服务器', 180000, true),
    ('P003', '青禾C300存储', '存储', 90000, true),
    ('P004', '青禾D400存储', '存储', 150000, true),
    ('P005', '青禾N100交换机', '网络', 60000, true),
    ('P006', '青禾N200路由器', '网络', 80000, true),
    ('P007', '旧版S100存储', '存储', 50000, false),
    ('P008', '青禾A200服务器', '服务器', 160000, true)
ON CONFLICT (product_id) DO UPDATE SET
    product_name = EXCLUDED.product_name, category = EXCLUDED.category,
    unit_price_cents = EXCLUDED.unit_price_cents, active = EXCLUDED.active;

INSERT INTO enterprise_demo.sales_orders
    (order_id, customer_id, product_id, order_date, region, quantity, unit_price_cents, status) VALUES
    ('O001', 'C001', 'P001', '2026-06-01', '华东', 2, 120000, 'completed'),
    ('O002', 'C002', 'P002', '2026-06-02', '华南', 1, 180000, 'completed'),
    ('O003', 'C003', 'P003', '2026-06-03', '华北', 3, 90000, 'completed'),
    ('O004', 'C004', 'P004', '2026-06-04', '西南', 1, 150000, 'completed'),
    ('O005', 'C005', 'P005', '2026-06-05', '华东', 5, 60000, 'completed'),
    ('O006', 'C006', 'P001', '2026-06-06', '华南', 2, 120000, 'completed'),
    ('O007', 'C007', 'P006', '2026-06-07', '华北', 2, 80000, 'completed'),
    ('O008', 'C008', 'P003', '2026-06-08', '西南', 2, 90000, 'completed'),
    ('O009', 'C009', 'P002', '2026-06-09', '华东', 1, 180000, 'completed'),
    ('O010', 'C010', 'P005', '2026-06-10', '华南', 4, 60000, 'completed'),
    ('O011', 'C011', 'P008', '2026-06-11', '华北', 2, 160000, 'completed'),
    ('O012', 'C012', 'P006', '2026-06-12', '西南', 3, 80000, 'completed'),
    ('O013', 'C001', 'P003', '2026-06-13', '华东', 4, 90000, 'completed'),
    ('O014', 'C002', 'P004', '2026-06-14', '华南', 2, 150000, 'completed'),
    ('O015', 'C003', 'P005', '2026-06-15', '华北', 6, 60000, 'completed'),
    ('O016', 'C004', 'P001', '2026-06-16', '西南', 1, 120000, 'completed'),
    ('O017', 'C005', 'P002', '2026-06-17', '华东', 1, 180000, 'cancelled'),
    ('O018', 'C006', 'P003', '2026-06-18', '华南', 2, 90000, 'returned'),
    ('O019', 'C007', 'P004', '2026-06-19', '华北', 1, 150000, 'completed'),
    ('O020', 'C008', 'P005', '2026-06-20', '西南', 2, 60000, 'completed'),
    ('O021', 'C009', 'P006', '2026-06-21', '华东', 3, 80000, 'completed'),
    ('O022', 'C010', 'P008', '2026-06-22', '华南', 1, 160000, 'completed'),
    ('O023', 'C011', 'P001', '2026-06-23', '华北', 1, 120000, 'cancelled'),
    ('O024', 'C012', 'P003', '2026-06-24', '西南', 2, 90000, 'completed'),
    ('O025', 'C001', 'P008', '2026-06-25', '华东', 1, 160000, 'completed'),
    ('O026', 'C002', 'P005', '2026-06-26', '华南', 3, 60000, 'completed'),
    ('O027', 'C003', 'P006', '2026-06-27', '华北', 1, 80000, 'returned'),
    ('O028', 'C004', 'P008', '2026-06-28', '西南', 1, 160000, 'completed'),
    ('O029', 'C006', 'P002', '2026-06-29', '华南', 1, 180000, 'completed'),
    ('O030', 'C011', 'P004', '2026-06-30', '华北', 1, 150000, 'completed')
ON CONFLICT (order_id) DO UPDATE SET
    customer_id = EXCLUDED.customer_id, product_id = EXCLUDED.product_id,
    order_date = EXCLUDED.order_date, region = EXCLUDED.region,
    quantity = EXCLUDED.quantity, unit_price_cents = EXCLUDED.unit_price_cents,
    status = EXCLUDED.status;

INSERT INTO enterprise_demo.inventory_snapshots
    (snapshot_date, warehouse, product_id, on_hand, reserved, safety_stock) VALUES
    ('2026-06-30', '上海仓', 'P001', 20, 5, 10),
    ('2026-06-30', '上海仓', 'P002', 8, 2, 8),
    ('2026-06-30', '上海仓', 'P003', 15, 3, 10),
    ('2026-06-30', '上海仓', 'P004', 4, 1, 6),
    ('2026-06-30', '深圳仓', 'P001', 12, 4, 10),
    ('2026-06-30', '深圳仓', 'P002', 6, 1, 8),
    ('2026-06-30', '深圳仓', 'P003', 18, 6, 10),
    ('2026-06-30', '深圳仓', 'P004', 5, 2, 6),
    ('2026-06-30', '深圳仓', 'P005', 25, 5, 15),
    ('2026-06-30', '北京仓', 'P001', 9, 2, 10),
    ('2026-06-30', '北京仓', 'P003', 14, 4, 10),
    ('2026-06-30', '北京仓', 'P005', 20, 10, 15),
    ('2026-06-30', '北京仓', 'P008', 7, 2, 8),
    ('2026-07-01', '上海仓', 'P001', 22, 5, 10),
    ('2026-07-01', '深圳仓', 'P003', 17, 6, 10),
    ('2026-07-01', '北京仓', 'P005', 21, 9, 15)
ON CONFLICT (snapshot_date, warehouse, product_id) DO UPDATE SET
    on_hand = EXCLUDED.on_hand, reserved = EXCLUDED.reserved, safety_stock = EXCLUDED.safety_stock;

INSERT INTO enterprise_demo.support_tickets
    (ticket_id, customer_id, opened_date, region, category, priority, status,
     first_response_hours, resolution_hours) VALUES
    ('T001', 'C001', '2026-06-01', '华东', '故障', 'high', 'resolved', 1.5, 6.0),
    ('T002', 'C002', '2026-06-02', '华南', '咨询', 'low', 'resolved', 4.0, 12.0),
    ('T003', 'C003', '2026-06-03', '华北', '变更', 'medium', 'resolved', 2.5, 10.0),
    ('T004', 'C004', '2026-06-04', '西南', '投诉', 'high', 'open', 0.5, NULL),
    ('T005', 'C005', '2026-06-05', '华东', '咨询', 'medium', 'resolved', 3.0, 8.0),
    ('T006', 'C006', '2026-06-06', '华南', '故障', 'high', 'resolved', 1.0, 4.0),
    ('T007', 'C007', '2026-06-07', '华北', '咨询', 'low', 'resolved', 5.0, 24.0),
    ('T008', 'C008', '2026-06-08', '西南', '故障', 'medium', 'pending', 2.0, NULL),
    ('T009', 'C009', '2026-06-09', '华东', '变更', 'high', 'resolved', 1.5, 7.0),
    ('T010', 'C010', '2026-06-10', '华南', '咨询', 'low', 'resolved', 3.5, 16.0),
    ('T011', 'C011', '2026-06-11', '华北', '投诉', 'high', 'open', 1.0, NULL),
    ('T012', 'C012', '2026-06-12', '西南', '故障', 'low', 'resolved', 4.5, 20.0),
    ('T013', 'C001', '2026-06-13', '华东', '咨询', 'medium', 'resolved', 2.0, 9.0),
    ('T014', 'C002', '2026-06-14', '华南', '故障', 'high', 'resolved', 1.5, 5.0),
    ('T015', 'C003', '2026-06-15', '华北', '变更', 'medium', 'resolved', 2.5, 11.0),
    ('T016', 'C004', '2026-06-16', '西南', '投诉', 'medium', 'pending', 3.0, NULL)
ON CONFLICT (ticket_id) DO UPDATE SET
    customer_id = EXCLUDED.customer_id, opened_date = EXCLUDED.opened_date,
    region = EXCLUDED.region, category = EXCLUDED.category, priority = EXCLUDED.priority,
    status = EXCLUDED.status, first_response_hours = EXCLUDED.first_response_hours,
    resolution_hours = EXCLUDED.resolution_hours;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'enterprise_reader') THEN
        CREATE ROLE enterprise_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
END
$$;
ALTER ROLE enterprise_reader NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE enterprise_reader SET default_transaction_read_only = on;
ALTER ROLE enterprise_reader SET statement_timeout = '3s';
ALTER ROLE enterprise_reader SET lock_timeout = '800ms';
GRANT CONNECT ON DATABASE enterprise_rag TO enterprise_reader;
GRANT USAGE ON SCHEMA enterprise_demo TO enterprise_reader;
GRANT SELECT ON
    enterprise_demo.customers,
    enterprise_demo.products,
    enterprise_demo.sales_orders,
    enterprise_demo.inventory_snapshots,
    enterprise_demo.support_tickets
TO enterprise_reader;
REVOKE CREATE ON SCHEMA enterprise_demo FROM enterprise_reader;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON
    enterprise_demo.customers,
    enterprise_demo.products,
    enterprise_demo.sales_orders,
    enterprise_demo.inventory_snapshots,
    enterprise_demo.support_tickets
FROM enterprise_reader;

SELECT length(:'reader_password') >= 24 AS configure_reader \gset
\if :configure_reader
ALTER ROLE enterprise_reader LOGIN PASSWORD :'reader_password';
\endif
COMMIT;
