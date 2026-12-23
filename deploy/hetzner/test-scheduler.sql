-- Disposable source tables for the AVORA outbox tests only.
CREATE TABLE users (id serial PRIMARY KEY, name text, role text, specialization text, department text, email text, phone text, password text, status text, last_login_ip text, reports_to_id int, created_at timestamp);
CREATE TABLE employee_profiles (id serial PRIMARY KEY, user_id int, employee_code text, designation text, department text, employment_type text, work_shift text, work_location text, reporting_manager text, salary_ctc numeric, bank_name text, bank_account_no text, bank_ifsc text, aadhaar_no text, pan_no text, passport_no text, joining_date date, updated_at timestamp);
CREATE TABLE tasks (id serial PRIMARY KEY, user_id int, title text, description text, priority text, task_date date, status text, total_active_seconds int);
CREATE TABLE accounts_quotations (id serial PRIMARY KEY, quotation_no text, client_name text, project_title text, department text, estimated_amount numeric, status text);
CREATE TABLE accounts_work_confirmed (id serial PRIMARY KEY, project_name text, client_name text, project_category text, confirmed_quotation_no text, quotation_amount numeric, advance_received numeric, balance_amount numeric, billing_status text, designer_assigned text, production_status text, job_card_no text);
CREATE TABLE enquiries_register (id serial PRIMARY KEY, drop_reason text, sl_no int, department text, project_name text, client_name text, client_phone text, client_email text, designer_id int, designer_name text, quotation_number text, quotation_amount numeric, job_card_no text, status text, linked_task_id int, linked_quotation_id int, linked_work_confirmed_id int);
CREATE TABLE complaints_register (id serial PRIMARY KEY, sl_no int, complaint_date date, client_name text, category text, complaint_details text, rectified_date date, rectified_by text, status text, linked_task_id int);
ALTER TABLE enquiries_register ADD start_date date DEFAULT CURRENT_DATE, ADD sub_category text, ADD priority text, ADD target_date date, ADD remarks text, ADD site_location text, ADD design_assigned_date date, ADD design_approved_date date, ADD job_card_date date, ADD production_added_at timestamp, ADD follow_up_date date;
ALTER TABLE tasks ADD is_break boolean DEFAULT false, ADD deadline_at timestamp, ADD completed_at timestamp, ADD reason text;
ALTER TABLE complaints_register ADD resolution_notes text, ADD client_phone text, ADD linked_task_title text;
ALTER TABLE accounts_work_confirmed ADD job_card_date date;
CREATE TABLE accounts_purchases (id serial PRIMARY KEY, amount numeric, paid_amount numeric);
ALTER TABLE tasks ADD created_at timestamp DEFAULT CURRENT_TIMESTAMP, ADD updated_at timestamp DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE enquiries_register ADD created_at timestamp DEFAULT CURRENT_TIMESTAMP, ADD updated_at timestamp DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE complaints_register ADD created_at timestamp DEFAULT CURRENT_TIMESTAMP, ADD updated_at timestamp DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE accounts_work_confirmed ADD created_at timestamp DEFAULT CURRENT_TIMESTAMP, ADD updated_at timestamp DEFAULT CURRENT_TIMESTAMP;
