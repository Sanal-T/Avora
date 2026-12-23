-- Disposable source table for the AVORA outbox tests only.
CREATE TABLE quotations (
 id serial PRIMARY KEY, quote_id text, quote_no text, quote_version int, project_name text, client_name text,
 material_items jsonb, expenses jsonb, designer_name text, estimator_name text, status text, approval_status text,
 active_option_index int, subtotal numeric, tax_percent numeric, tax_amount numeric, rounded_total numeric,
 grand_total numeric, options jsonb, approval_notes text, approved_at timestamp, approved_by text, category text,
 category_ref_no text, contact_number text, created_at timestamp, is_locked int, locked_at timestamp, locked_by text,
 ms_rate_mode text, place text, pre_tax_total numeric, products jsonb, profit_amount numeric, profit_percent numeric,
 quotation_line_items jsonb, quote_date date, saved_to_vault int, site_address text, specification text,
 updated_at timestamp, work_description text
);
