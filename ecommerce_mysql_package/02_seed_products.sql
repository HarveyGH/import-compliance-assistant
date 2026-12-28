-- ============================================================
-- Seed: 40 Products across 6 categories
-- ============================================================
USE ecommerce_ai_test;

INSERT INTO products (sku,name,category,sub_category,brand,base_price_usd,stock_qty,weight_kg,is_digital) VALUES
-- Electronics
('ELEC-001','Wireless Noise-Cancelling Headphones','Electronics','Audio','SoundMax',149.99,200,0.280,0),
('ELEC-002','Mechanical Keyboard – TKL RGB','Electronics','Input Devices','KeyCraft',89.99,150,0.820,0),
('ELEC-003','4K USB-C Monitor 27"','Electronics','Displays','ViewPro',399.99,60,5.400,0),
('ELEC-004','Portable SSD 1TB','Electronics','Storage','DataVault',109.99,300,0.050,0),
('ELEC-005','Smart Home Hub v3','Electronics','Smart Home','NestIQ',79.99,120,0.180,0),
('ELEC-006','Wireless Charging Pad 15W','Electronics','Accessories','ChargeFast',34.99,400,0.090,0),
('ELEC-007','Gaming Mouse 16000 DPI','Electronics','Input Devices','PixelEdge',59.99,250,0.110,0),
('ELEC-008','True Wireless Earbuds','Electronics','Audio','SoundMax',99.99,180,0.050,0),
-- Clothing
('CLTH-001','Men Slim-Fit Chinos','Clothing','Bottoms','UrbanThread',49.99,500,0.350,0),
('CLTH-002','Women Running Jacket','Clothing','Outerwear','SwiftRun',89.99,200,0.420,0),
('CLTH-003','Unisex Organic Cotton Tee','Clothing','Tops','GreenWear',29.99,600,0.180,0),
('CLTH-004','Men Merino Wool Sweater','Clothing','Tops','AlpineKnit',119.99,120,0.460,0),
('CLTH-005','Women High-Rise Yoga Pants','Clothing','Activewear','FlexForm',64.99,300,0.280,0),
('CLTH-006','Kids Rain Boots','Clothing','Footwear','RainPal',34.99,400,0.520,0),
-- Books & Media (digital and physical)
('BOOK-001','Python for Data Science – 3rd Ed.','Books','Technology','OReilly Press',54.99,9999,0.680,0),
('BOOK-002','The AI Revolution (eBook)','Books','Technology','FuturePub',19.99,9999,0.000,1),
('BOOK-003','World Atlas Deluxe Edition','Books','Reference','GeoBooks',79.99,80,1.800,0),
('BOOK-004','Learn Spanish in 30 Days (eBook)','Books','Language','LinguaPress',14.99,9999,0.000,1),
-- Home & Kitchen
('HOME-001','Stainless Steel Cookware Set 10pc','Home & Kitchen','Cookware','ChefLine',199.99,90,4.200,0),
('HOME-002','Bamboo Cutting Board Set','Home & Kitchen','Kitchen Tools','EcoBamboo',39.99,250,1.100,0),
('HOME-003','Smart Air Purifier','Home & Kitchen','Appliances','AirPure',249.99,70,4.800,0),
('HOME-004','Robot Vacuum Cleaner','Home & Kitchen','Appliances','CleanBot',349.99,55,3.200,0),
('HOME-005','Weighted Blanket 15lb','Home & Kitchen','Bedding','DreamRest',89.99,140,6.800,0),
('HOME-006','Espresso Machine Semi-Auto','Home & Kitchen','Appliances','BrewMaster',299.99,45,5.600,0),
-- Sports & Outdoors
('SPRT-001','Yoga Mat Premium 6mm','Sports','Fitness','ZenFlex',49.99,300,1.100,0),
('SPRT-002','Resistance Bands Set 5pc','Sports','Fitness','PowerBand',24.99,500,0.380,0),
('SPRT-003','Trekking Poles Carbon Fibre','Sports','Outdoor','SummitPro',79.99,120,0.430,0),
('SPRT-004','Cycling Helmet MIPS','Sports','Cycling','SafeRide',129.99,80,0.320,0),
('SPRT-005','Fitness Tracker Band','Sports','Wearable','FitPulse',69.99,200,0.035,0),
-- Software & Subscriptions (digital)
('SOFT-001','Photo Editing Suite (1-yr licence)','Software','Creative',NULL,79.99,9999,0.000,1),
('SOFT-002','VPN Service – 2-yr plan','Software','Security',NULL,59.99,9999,0.000,1),
('SOFT-003','Cloud Storage 2TB (1-yr)','Software','Productivity',NULL,39.99,9999,0.000,1),
('SOFT-004','Password Manager (Family, 1-yr)','Software','Security',NULL,49.99,9999,0.000,1),
-- Beauty & Personal Care
('BEAU-001','Vitamin C Serum 30ml','Beauty','Skincare','GlowLab',44.99,300,0.060,0),
('BEAU-002','Electric Toothbrush Sonic Pro','Beauty','Oral Care','BrightSmile',79.99,150,0.190,0),
('BEAU-003','Natural Shampoo Bar (2-pack)','Beauty','Hair Care','EcoGlow',18.99,400,0.140,0),
('BEAU-004','Retinol Night Cream 50ml','Beauty','Skincare','GlowLab',54.99,200,0.070,0),
-- Pet Supplies
('PETS-001','Orthopedic Dog Bed Large','Pet Supplies','Dogs','PawRest',89.99,100,2.800,0),
('PETS-002','Automatic Cat Feeder Wi-Fi','Pet Supplies','Cats','FeedMeow',99.99,80,1.200,0);

