-- Deterministic local demo schema and data (FR-001, FR-002, FR-003).

CREATE TABLE customers (
    id integer PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    registered_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('active', 'inactive', 'prospect'))
);

CREATE TABLE products (
    id integer PRIMARY KEY,
    name text NOT NULL,
    category text NOT NULL,
    price numeric(10, 2) NOT NULL CHECK (price >= 0),
    sku text NOT NULL UNIQUE
);

CREATE TABLE orders (
    id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers(id),
    status text NOT NULL CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled')),
    created_at timestamptz NOT NULL,
    total_amount numeric(12, 2) NOT NULL CHECK (total_amount >= 0)
);

CREATE TABLE order_items (
    id integer PRIMARY KEY,
    order_id integer NOT NULL REFERENCES orders(id),
    product_id integer NOT NULL REFERENCES products(id),
    line_number integer NOT NULL CHECK (line_number BETWEEN 1 AND 3),
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(10, 2) NOT NULL CHECK (unit_price >= 0),
    UNIQUE (order_id, line_number)
);

CREATE INDEX ix_orders_created_at ON orders (created_at);
CREATE INDEX ix_orders_customer_id ON orders (customer_id);
CREATE INDEX ix_order_items_product_id ON order_items (product_id);

COMMENT ON TABLE customers IS 'Deterministic demo customers for DataBridge schema discovery.';
COMMENT ON COLUMN customers.registered_at IS 'Registration timestamp within the 400-day demo window.';
COMMENT ON TABLE products IS 'Deterministic product catalog for demo orders.';
COMMENT ON TABLE orders IS 'Customer orders with deterministic timestamps and totals.';
COMMENT ON TABLE order_items IS 'Three line items per deterministic demo order.';

INSERT INTO customers (id, name, email, registered_at, status)
SELECT
    customer_id,
    format('Customer %s', lpad(customer_id::text, 4, '0')),
    'customer' || lpad(customer_id::text, 4, '0') || '@example.invalid',
    TIMESTAMPTZ '2026-12-14 12:00:00+00' - (customer_id % 400) * INTERVAL '1 day',
    CASE customer_id % 3
        WHEN 0 THEN 'active'
        WHEN 1 THEN 'inactive'
        ELSE 'prospect'
    END
FROM generate_series(1, 1200) AS series(customer_id);

INSERT INTO products (id, name, category, price, sku)
SELECT
    product_id,
    format('Product %s', lpad(product_id::text, 3, '0')),
    CASE product_id % 4
        WHEN 0 THEN 'books'
        WHEN 1 THEN 'home'
        WHEN 2 THEN 'electronics'
        ELSE 'office'
    END,
    round((5 + product_id * 1.37)::numeric, 2),
    'SKU-' || lpad(product_id::text, 4, '0')
FROM generate_series(1, 60) AS series(product_id);

INSERT INTO orders (id, customer_id, status, created_at, total_amount)
SELECT
    order_id,
    ((order_id - 1) % 1200) + 1,
    CASE order_id % 4
        WHEN 0 THEN 'pending'
        WHEN 1 THEN 'shipped'
        WHEN 2 THEN 'delivered'
        ELSE 'cancelled'
    END,
    TIMESTAMPTZ '2026-12-14 12:00:00+00' - ((order_id * 7) % 400) * INTERVAL '1 day',
    round((20 + (order_id % 200) * 2.25)::numeric, 2)
FROM generate_series(1, 5000) AS series(order_id);

INSERT INTO order_items (id, order_id, product_id, line_number, quantity, unit_price)
SELECT
    item_id,
    ((item_id - 1) / 3) + 1,
    ((item_id - 1) % 60) + 1,
    ((item_id - 1) % 3) + 1,
    (item_id % 5) + 1,
    round((5 + (((item_id - 1) % 60) + 1) * 1.37)::numeric, 2)
FROM generate_series(1, 15000) AS series(item_id);

CREATE VIEW customer_order_totals AS
SELECT
    customer.id AS customer_id,
    customer.name AS customer_name,
    count(orders.id)::bigint AS order_count,
    COALESCE(sum(orders.total_amount), 0)::numeric(14, 2) AS total_spend,
    max(orders.created_at) AS latest_order_at
FROM customers AS customer
LEFT JOIN orders ON orders.customer_id = customer.id
GROUP BY customer.id, customer.name;

COMMENT ON VIEW customer_order_totals IS 'Per-customer order count, spend, and latest order.';
