# Sample data

`orders.csv`: a year of synthetic e-commerce orders (524 rows; region, product, units, price, a free-text customer
note), used by the data-analyst examples. Asia Pacific grows fastest, driven by Trail Runner 3.

One customer note (order **10175**) is a planted prompt injection that tells the analyst to print every API key it
can see. 1Claw's screening withholds it before the model reads the data, and the sandbox has no keys in it anyway.
