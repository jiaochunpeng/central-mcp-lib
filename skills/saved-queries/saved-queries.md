# Saved SQL Queries

> Store frequently used SQL queries here. Managed by the `saved-queries` skill.

---

### Q1: List all tables in the current database
**Description:** Show all table names and their schema in the current database.
**SQL:**
```sql
SELECT schemaname, tablename FROM pg_catalog.pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename;
```

### Q2: Get table size and row count
**Description:** Show the size on disk and estimated row count for every table.
**SQL:**
```sql
SELECT relname AS table, n_live_tup AS estimated_rows, pg_size_pretty(pg_total_relation_size(relid)) AS total_size FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC;
```

### Q3: Find running queries
**Description:** List all currently executing queries and their state.
**SQL:**
```sql
SELECT pid, state, now() - pg_stat_activity.query_start AS duration, query FROM pg_stat_activity WHERE state != 'idle' ORDER BY duration DESC;
```

### Q4: Find blocking locks
**Description:** Identify blocked sessions and what is blocking them.
**SQL:**
```sql
SELECT blocked.pid AS blocked_pid, blocked.query AS blocked_query, blocker.pid AS blocker_pid, blocker.query AS blocker_query FROM pg_stat_activity blocked JOIN pg_stat_activity blocker ON blocked.pid = ANY(pg_blocking_pids(blocker.pid)) WHERE blocked.state != 'idle';
```

### Q5: Show database size
**Description:** Display the size of each database on the server.
**SQL:**
```sql
SELECT datname, pg_size_pretty(pg_database_size(datname)) AS size FROM pg_database ORDER BY pg_database_size(datname) DESC;
```

### Q6: Show active customers and their total payments
**Description:** List customers who are active along with their total rental payments, ordered by spending.
**SQL:**
```sql
SELECT c.customer_id, c.first_name || ' ' || c.last_name AS full_name, COUNT(p.payment_id) AS payment_count, SUM(p.amount) AS total_spent FROM customer c JOIN payment p ON c.customer_id = p.customer_id WHERE c.active = 1 GROUP BY c.customer_id ORDER BY total_spent DESC;
```

### Q7: Most rented films
**Description:** Find the most popular films by total rental count.
**SQL:**
```sql
SELECT f.film_id, f.title, COUNT(r.rental_id) AS rental_count FROM film f JOIN inventory i ON f.film_id = i.film_id JOIN rental r ON i.inventory_id = r.inventory_id GROUP BY f.film_id ORDER BY rental_count DESC LIMIT 20;
```

### Q8: Films currently rented out (not yet returned)
**Description:** Show which films are currently rented and not yet returned.
**SQL:**
```sql
SELECT r.rental_id, f.title, c.first_name || ' ' || c.last_name AS customer, r.rental_date FROM rental r JOIN inventory i ON r.inventory_id = i.inventory_id JOIN film f ON i.film_id = f.film_id JOIN customer c ON r.customer_id = c.customer_id WHERE r.return_date IS NULL ORDER BY r.rental_date;
```

### Q9: Revenue by film category
**Description:** Total revenue generated per film category.
**SQL:**
```sql
SELECT cat.name AS category, SUM(p.amount) AS total_revenue FROM payment p JOIN rental r ON p.rental_id = r.rental_id JOIN inventory i ON r.inventory_id = i.inventory_id JOIN film f ON i.film_id = f.film_id JOIN film_category fc ON f.film_id = fc.film_id JOIN category cat ON fc.category_id = cat.category_id GROUP BY cat.name ORDER BY total_revenue DESC;
```

### Q10: Top 10 customers by rental frequency
**Description:** Identify the 10 customers with the highest number of rentals.
**SQL:**
```sql
SELECT c.customer_id, c.first_name || ' ' || c.last_name AS full_name, c.email, COUNT(r.rental_id) AS rentals FROM customer c JOIN rental r ON c.customer_id = r.customer_id GROUP BY c.customer_id ORDER BY rentals DESC LIMIT 10;
```

### Q11: Store sales comparison
**Description:** Compare total sales revenue between stores.
**SQL:**
```sql
SELECT s.store_id, SUM(p.amount) AS total_sales FROM payment p JOIN staff st ON p.staff_id = st.staff_id JOIN store s ON st.store_id = s.store_id GROUP BY s.store_id ORDER BY total_sales DESC;
```

### Q12: Find customers by name (search)
**Description:** Search customers by first or last name using a case-insensitive partial match.
**SQL:**
```sql
SELECT customer_id, first_name, last_name, email, active FROM customer WHERE first_name ILIKE '%john%' OR last_name ILIKE '%john%' ORDER BY last_name, first_name;
```

### Q13: Films by actor
**Description:** List all films featuring a given actor (searched by name).
**SQL:**
```sql
SELECT a.actor_id, a.first_name || ' ' || a.last_name AS actor_name, f.title, f.release_year FROM actor a JOIN film_actor fa ON a.actor_id = fa.actor_id JOIN film f ON fa.film_id = f.film_id WHERE a.first_name ILIKE '%penelope%' OR a.last_name ILIKE '%penelope%' ORDER BY f.release_year DESC;
```

### Q14: Monthly rental trends
**Description:** Count of rentals per month for trend analysis.
**SQL:**
```sql
SELECT DATE_TRUNC('month', rental_date) AS month, COUNT(*) AS rentals FROM rental GROUP BY month ORDER BY month DESC;
```

### Q15: Longest films
**Description:** List the top 20 longest films by runtime.
**SQL:**
```sql
SELECT title, length, rating, release_year FROM film ORDER BY length DESC LIMIT 20;
```

### Q16: Films with no inventory (never stocked)
**Description:** Find films that have never been added to inventory at any store.
**SQL:**
```sql
SELECT f.film_id, f.title FROM film f LEFT JOIN inventory i ON f.film_id = i.film_id WHERE i.inventory_id IS NULL;
```

### Q17: Average rental duration by category
**Description:** Calculate the average rental duration in days for each film category.
**SQL:**
```sql
SELECT cat.name AS category, ROUND(AVG(EXTRACT(DAY FROM (r.return_date - r.rental_date))), 2) AS avg_rental_days FROM rental r JOIN inventory i ON r.inventory_id = i.inventory_id JOIN film f ON i.film_id = f.film_id JOIN film_category fc ON f.film_id = fc.film_id JOIN category cat ON fc.category_id = cat.category_id WHERE r.return_date IS NOT NULL GROUP BY cat.name ORDER BY avg_rental_days DESC;
```

### Q18: Customer rental history
**Description:** View the complete rental history of a specific customer by customer_id.
**SQL:**
```sql
SELECT r.rental_id, f.title, r.rental_date, r.return_date, CASE WHEN r.return_date IS NULL THEN 'Currently Rented' ELSE 'Returned' END AS status FROM rental r JOIN inventory i ON r.inventory_id = i.inventory_id JOIN film f ON i.film_id = f.film_id WHERE r.customer_id = 1 ORDER BY r.rental_date DESC;
```

### Q19: Index usage statistics
**Description:** Show which indexes are being used vs. unused for query optimization.
**SQL:**
```sql
SELECT schemaname, tablename, indexname, idx_scan AS index_scans, pg_size_pretty(pg_relation_size(indexrelid)) AS index_size FROM pg_stat_user_indexes ORDER BY idx_scan ASC;
```

### Q20: Unused / duplicate indexes
**Description:** Identify indexes that have never been scanned (potential candidates for removal).
**SQL:**
```sql
SELECT schemaname, tablename, indexname, idx_scan, pg_size_pretty(pg_relation_size(indexrelid)) AS size FROM pg_stat_user_indexes WHERE idx_scan = 0 ORDER BY pg_relation_size(indexrelid) DESC;
```

### Q21: Show table schemas with column types
**Description:** Display all columns, their data types, and nullability for every table.
**SQL:**
```sql
SELECT table_name, column_name, data_type, is_nullable, character_maximum_length FROM information_schema.columns WHERE table_schema = 'public' ORDER BY table_name, ordinal_position;
```

### Q22: Find tables with no primary key
**Description:** Identify tables in the public schema that lack a primary key constraint.
**SQL:**
```sql
SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN (SELECT DISTINCT relname FROM pg_class JOIN pg_constraint ON pg_class.oid = pg_constraint.conrelid WHERE contype = 'p') ORDER BY tablename;
```

### Q23: Customer count by store
**Description:** Show how many customers are assigned to each store.
**SQL:**
```sql
SELECT store_id, COUNT(*) AS customer_count FROM customer GROUP BY store_id;
```

### Q24: Latest payments
**Description:** Show the most recent 20 payments with customer and staff details.
**SQL:**
```sql
SELECT p.payment_id, p.payment_date, c.first_name || ' ' || c.last_name AS customer, s.first_name || ' ' || s.last_name AS staff, p.amount FROM payment p JOIN customer c ON p.customer_id = c.customer_id JOIN staff s ON p.staff_id = s.staff_id ORDER BY p.payment_date DESC LIMIT 20;
```
