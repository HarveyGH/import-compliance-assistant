-- ============================================================
-- Sample Queries for International E-Commerce AI Testing
-- Useful as test prompts for Gemma 4 (local)
-- ============================================================
USE ecommerce_ai_test;

-- Q1. Revenue by country (top 10)
SELECT c.country_name,
       COUNT(DISTINCT o.order_id)   AS total_orders,
       ROUND(SUM(o.total_usd),2)    AS revenue_usd,
       ROUND(AVG(o.total_usd),2)    AS avg_order_usd
FROM orders o
JOIN customers c USING (customer_id)
WHERE o.order_status NOT IN ('cancelled','refunded')
GROUP BY c.country_name
ORDER BY revenue_usd DESC
LIMIT 10;

-- Q2. Best-selling products globally
SELECT p.name, p.category,
       SUM(oi.quantity)          AS units_sold,
       ROUND(SUM(oi.line_total_usd),2) AS revenue_usd
FROM order_items oi
JOIN products p USING (product_id)
JOIN orders o   USING (order_id)
WHERE o.order_status NOT IN ('cancelled','refunded')
GROUP BY p.product_id
ORDER BY units_sold DESC
LIMIT 10;

-- Q3. Customer lifetime value by region
SELECT c.country_name,
       COUNT(c.customer_id)             AS customers,
       ROUND(AVG(o.total_usd),2)        AS avg_order_usd,
       ROUND(SUM(o.total_usd)
             / COUNT(DISTINCT c.customer_id),2) AS avg_ltv_usd
FROM customers c
JOIN orders o USING (customer_id)
WHERE o.order_status = 'delivered'
GROUP BY c.country_name
ORDER BY avg_ltv_usd DESC;

-- Q4. Payment method distribution by country
SELECT c.country_name, o.payment_method,
       COUNT(*) AS order_count
FROM orders o
JOIN customers c USING (customer_id)
GROUP BY c.country_name, o.payment_method
ORDER BY c.country_name, order_count DESC;

-- Q5. Monthly revenue trend
SELECT DATE_FORMAT(created_at,'%Y-%m') AS month,
       COUNT(*)                         AS orders,
       ROUND(SUM(total_usd),2)          AS revenue_usd
FROM orders
WHERE order_status NOT IN ('cancelled','refunded')
GROUP BY month
ORDER BY month;

-- Q6. Customers with no orders (churn candidates)
SELECT customer_id, first_name, last_name, country_name,
       registration_ts
FROM customers
WHERE customer_id NOT IN (SELECT DISTINCT customer_id FROM orders)
ORDER BY registration_ts;

-- Q7. High-value orders (> $500 USD)
SELECT o.order_id, c.first_name, c.last_name,
       c.country_name, o.total_usd, o.order_status
FROM orders o
JOIN customers c USING (customer_id)
WHERE o.total_usd > 500
ORDER BY o.total_usd DESC;

-- Q8. Cross-sell — products often bought together
SELECT a.product_id AS prod_a, pa.name AS name_a,
       b.product_id AS prod_b, pb.name AS name_b,
       COUNT(*) AS co_occurrences
FROM order_items a
JOIN order_items b ON a.order_id = b.order_id AND a.product_id < b.product_id
JOIN products pa ON a.product_id = pa.product_id
JOIN products pb ON b.product_id = pb.product_id
GROUP BY a.product_id, b.product_id
ORDER BY co_occurrences DESC
LIMIT 15;

