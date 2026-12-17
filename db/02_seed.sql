-- All data below is fictional.
INSERT INTO employees (id, name, email, phone, department, role) VALUES
 ('E101', 'Asha Verma',  'asha.verma@example.com',  '+91-90000-00101', 'Engineering', 'employee'),
 ('E102', 'Rohan Mehta', 'rohan.mehta@example.com', '+91-90000-00102', 'Engineering', 'employee'),
 ('E103', 'Neha Iyer',   'neha.iyer@example.com',   '+91-90000-00103', 'Finance',     'employee'),
 ('E104', 'Kabir Singh', 'kabir.singh@example.com', '+91-90000-00104', 'IT',          'employee'),
 ('E105', 'Priya Nair',  'priya.nair@example.com',  '+91-90000-00105', 'HR',          'hr');

INSERT INTO leave_balances (employee_id, leave_type, total, used) VALUES
 ('E101', 'casual', 12, 3),
 ('E101', 'sick', 10, 1),
 ('E101', 'earned', 18, 7),
 ('E102', 'casual', 12, 4),
 ('E102', 'sick', 10, 2),
 ('E102', 'earned', 18, 5),
 ('E103', 'casual', 12, 6),
 ('E103', 'sick', 10, 0),
 ('E103', 'earned', 18, 9),
 ('E104', 'casual', 12, 1),
 ('E104', 'sick', 10, 5),
 ('E104', 'earned', 18, 2),
 ('E105', 'casual', 12, 2),
 ('E105', 'sick', 10, 3),
 ('E105', 'earned', 18, 11);
