CREATE EXTENSION vector;
CREATE TABLE users(id serial PRIMARY KEY, name text, email text UNIQUE, pw text, token text);
CREATE TABLE resources(id serial PRIMARY KEY, owner_id int REFERENCES users, title text, category text,
 quantity int CHECK(quantity>=0), condition text, location text, sharing text CHECK(sharing IN('Free','Donation','Paid')),
 parent_id int REFERENCES resources);
CREATE TABLE needs(id serial PRIMARY KEY, seeker_id int REFERENCES users, item text, category text, quantity int CHECK(quantity>0), location text);
CREATE TABLE requests(id serial PRIMARY KEY, need_id int REFERENCES needs, resource_id int REFERENCES resources,
 quantity int CHECK(quantity>0), status text DEFAULT 'Pending');
CREATE TABLE notifications(id serial PRIMARY KEY, user_id int REFERENCES users, message text, created timestamptz DEFAULT now());
CREATE TABLE agent_steps(id serial PRIMARY KEY, workflow text, agent text, output jsonb, created timestamptz DEFAULT now());
CREATE TABLE chunks(id serial PRIMARY KEY, source text, body text, embedding vector);
