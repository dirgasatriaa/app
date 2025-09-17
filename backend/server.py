from fastapi import FastAPI, APIRouter, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime, timezone, timedelta
import jwt
import hashlib
from enum import Enum

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# JWT Configuration
JWT_SECRET = os.environ.get('JWT_SECRET', 'your-secret-key-change-in-production')
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

# Create the main app
app = FastAPI(title="POS System API", version="2.0.0")
api_router = APIRouter(prefix="/api")

# Security
security = HTTPBearer()

# Helper functions
def prepare_for_mongo(data):
    """Convert datetime objects to ISO strings for MongoDB storage"""
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, datetime):
                data[key] = value.isoformat()
    return data

def parse_from_mongo(item):
    """Parse datetime strings back from MongoDB"""
    if isinstance(item, dict):
        for key, value in item.items():
            if key in ['created_at', 'updated_at', 'transaction_date'] and isinstance(value, str):
                try:
                    item[key] = datetime.fromisoformat(value)
                except ValueError:
                    pass
    return item

def hash_password(password: str) -> str:
    """Hash password using SHA-256"""
    return hashlib.sha256(password.encode()).hexdigest()

def verify_password(password: str, hashed: str) -> bool:
    """Verify password against hash"""
    return hash_password(password) == hashed

def create_access_token(data: dict):
    """Create JWT access token"""
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Get current authenticated user"""
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid authentication credentials")
        
        user = await db.users.find_one({"id": user_id})
        if user is None:
            raise HTTPException(status_code=401, detail="User not found")
        
        return parse_from_mongo(user)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")

# Enums
class UserRole(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    CASHIER = "cashier"

class PaymentMethod(str, Enum):
    CASH = "cash"
    CARD = "card"
    EWALLET = "e-wallet"

class TransactionStatus(str, Enum):
    COMPLETED = "completed"
    PENDING = "pending"
    CANCELLED = "cancelled"

# Models
class UserBase(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=100)
    role: UserRole = UserRole.CASHIER

class UserCreate(UserBase):
    password: str = Field(..., min_length=6)

class UserLogin(BaseModel):
    username: str
    password: str

class User(UserBase):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_active: bool = True

class CustomerBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=20)
    address: Optional[str] = Field(None, max_length=200)

class CustomerCreate(CustomerBase):
    pass

class Customer(CustomerBase):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    total_purchases: float = 0.0
    visit_count: int = 0

class ProductBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    price: float = Field(..., gt=0)
    stock: int = Field(..., ge=0)
    category: str = Field(..., min_length=1, max_length=100)
    sku: Optional[str] = Field(None, max_length=50)
    barcode: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=500)

class ProductCreate(ProductBase):
    pass

class ProductUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    price: Optional[float] = Field(None, gt=0)
    stock: Optional[int] = Field(None, ge=0)
    category: Optional[str] = Field(None, min_length=1, max_length=100)
    sku: Optional[str] = Field(None, max_length=50)
    barcode: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=500)

class Product(ProductBase):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class TransactionItem(BaseModel):
    product_id: str
    product_name: str
    quantity: int = Field(..., gt=0)
    unit_price: float = Field(..., gt=0)
    total_price: float = Field(..., gt=0)

class TransactionCreate(BaseModel):
    customer_id: Optional[str] = None
    items: List[TransactionItem]
    payment_method: PaymentMethod = PaymentMethod.CASH
    payment_amount: float = Field(..., gt=0)
    discount: float = Field(0, ge=0)
    tax: float = Field(0, ge=0)

class Transaction(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    transaction_number: str
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    cashier_id: str
    cashier_name: str
    items: List[TransactionItem]
    subtotal: float
    discount: float
    tax: float
    total_amount: float
    payment_method: PaymentMethod
    payment_amount: float
    change_amount: float
    status: TransactionStatus = TransactionStatus.COMPLETED
    transaction_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

# Authentication Routes
@api_router.post("/auth/register")
async def register(user_data: UserCreate, current_user: dict = Depends(get_current_user)):
    """Register new user (Admin only)"""
    if current_user["role"] != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admins can create users")
    
    try:
        # Check if username or email exists
        existing = await db.users.find_one({
            "$or": [{"username": user_data.username}, {"email": user_data.email}]
        })
        if existing:
            raise HTTPException(status_code=400, detail="Username or email already exists")
        
        # Create user
        user = User(**user_data.dict(exclude={"password"}))
        user_dict = user.dict()
        user_dict["password_hash"] = hash_password(user_data.password)
        user_dict = prepare_for_mongo(user_dict)
        
        await db.users.insert_one(user_dict)
        return {"message": "User created successfully", "user_id": user.id}
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Failed to create user: {str(e)}")

@api_router.post("/auth/login")
async def login(credentials: UserLogin):
    """User login"""
    try:
        user = await db.users.find_one({"username": credentials.username})
        if not user or not verify_password(credentials.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        
        if not user.get("is_active", True):
            raise HTTPException(status_code=401, detail="Account is disabled")
        
        # Create access token
        access_token = create_access_token(data={"sub": user["id"]})
        
        user = parse_from_mongo(user)
        user_response = User(**{k: v for k, v in user.items() if k != "password_hash"})
        
        return {
            "access_token": access_token,
            "token_type": "bearer",
            "user": user_response
        }
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Login failed: {str(e)}")

@api_router.get("/auth/me", response_model=User)
async def get_current_user_info(current_user: dict = Depends(get_current_user)):
    """Get current user information"""
    return User(**{k: v for k, v in current_user.items() if k != "password_hash"})

# Customer Routes
@api_router.post("/customers", response_model=Customer)
async def create_customer(customer_data: CustomerCreate, current_user: dict = Depends(get_current_user)):
    """Create new customer"""
    try:
        customer = Customer(**customer_data.dict())
        customer_dict = prepare_for_mongo(customer.dict())
        await db.customers.insert_one(customer_dict)
        return customer
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create customer: {str(e)}")

@api_router.get("/customers", response_model=List[Customer])
async def get_customers(
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(get_current_user)
):
    """Get all customers"""
    try:
        query = {}
        if search:
            query["$or"] = [
                {"name": {"$regex": search, "$options": "i"}},
                {"email": {"$regex": search, "$options": "i"}},
                {"phone": {"$regex": search, "$options": "i"}}
            ]
        
        cursor = db.customers.find(query).skip(skip).limit(limit).sort("created_at", -1)
        customers = await cursor.to_list(length=limit)
        customers = [parse_from_mongo(customer) for customer in customers]
        return [Customer(**customer) for customer in customers]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch customers: {str(e)}")

@api_router.get("/customers/{customer_id}", response_model=Customer)
async def get_customer(customer_id: str, current_user: dict = Depends(get_current_user)):
    """Get a specific customer by ID"""
    try:
        customer = await db.customers.find_one({"id": customer_id})
        
        if not customer:
            raise HTTPException(status_code=404, detail="Customer not found")
        
        customer = parse_from_mongo(customer)
        return Customer(**customer)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch customer: {str(e)}")

@api_router.put("/customers/{customer_id}", response_model=Customer)
async def update_customer(customer_id: str, customer_data: CustomerBase, current_user: dict = Depends(get_current_user)):
    """Update a customer"""
    try:
        # Check if customer exists
        existing_customer = await db.customers.find_one({"id": customer_id})
        if not existing_customer:
            raise HTTPException(status_code=404, detail="Customer not found")
        
        # Build update data
        update_data = {k: v for k, v in customer_data.dict().items() if v is not None}
        update_data = prepare_for_mongo(update_data)
        
        # Update in database
        await db.customers.update_one(
            {"id": customer_id},
            {"$set": update_data}
        )
        
        # Fetch and return updated customer
        updated_customer = await db.customers.find_one({"id": customer_id})
        updated_customer = parse_from_mongo(updated_customer)
        
        return Customer(**updated_customer)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update customer: {str(e)}")

@api_router.delete("/customers/{customer_id}")
async def delete_customer(customer_id: str, current_user: dict = Depends(get_current_user)):
    """Delete a customer"""
    try:
        # Check if customer exists
        existing_customer = await db.customers.find_one({"id": customer_id})
        if not existing_customer:
            raise HTTPException(status_code=404, detail="Customer not found")
        
        # Delete from database
        await db.customers.delete_one({"id": customer_id})
        
        return {"message": "Customer deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete customer: {str(e)}")

# Product Routes (Enhanced)
@api_router.post("/products", response_model=Product)
async def create_product(product_data: ProductCreate, current_user: dict = Depends(get_current_user)):
    """Create a new product"""
    try:
        # Check if SKU or barcode already exists
        if product_data.sku:
            existing = await db.products.find_one({"sku": product_data.sku})
            if existing:
                raise HTTPException(status_code=400, detail="SKU already exists")
        
        if product_data.barcode:
            existing = await db.products.find_one({"barcode": product_data.barcode})
            if existing:
                raise HTTPException(status_code=400, detail="Barcode already exists")
        
        product = Product(**product_data.dict())
        product_dict = prepare_for_mongo(product.dict())
        await db.products.insert_one(product_dict)
        return product
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Failed to create product: {str(e)}")

@api_router.get("/products/search/{barcode}", response_model=Product)
async def get_product_by_barcode(barcode: str, current_user: dict = Depends(get_current_user)):
    """Get product by barcode for scanning"""
    try:
        product = await db.products.find_one({"barcode": barcode})
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        
        product = parse_from_mongo(product)
        return Product(**product)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product: {str(e)}")

@api_router.get("/products", response_model=List[Product])
async def get_products(
    search: Optional[str] = None,
    category: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(get_current_user)
):
    """Get all products with optional search and filtering"""
    try:
        query = {}
        if search:
            query["$or"] = [
                {"name": {"$regex": search, "$options": "i"}},
                {"sku": {"$regex": search, "$options": "i"}},
                {"barcode": {"$regex": search, "$options": "i"}},
                {"description": {"$regex": search, "$options": "i"}}
            ]
        if category:
            query["category"] = {"$regex": category, "$options": "i"}
        
        cursor = db.products.find(query).skip(skip).limit(limit).sort("created_at", -1)
        products = await cursor.to_list(length=limit)
        products = [parse_from_mongo(product) for product in products]
        return [Product(**product) for product in products]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch products: {str(e)}")

@api_router.put("/products/{product_id}", response_model=Product)
async def update_product(product_id: str, product_data: ProductUpdate, current_user: dict = Depends(get_current_user)):
    """Update a product"""
    try:
        existing_product = await db.products.find_one({"id": product_id})
        if not existing_product:
            raise HTTPException(status_code=404, detail="Product not found")
        
        # Check for unique constraints
        if product_data.sku:
            existing_sku = await db.products.find_one({
                "sku": product_data.sku,
                "id": {"$ne": product_id}
            })
            if existing_sku:
                raise HTTPException(status_code=400, detail="SKU already exists")
                
        if product_data.barcode:
            existing_barcode = await db.products.find_one({
                "barcode": product_data.barcode,
                "id": {"$ne": product_id}
            })
            if existing_barcode:
                raise HTTPException(status_code=400, detail="Barcode already exists")
        
        update_data = {k: v for k, v in product_data.dict().items() if v is not None}
        update_data["updated_at"] = datetime.now(timezone.utc)
        update_data = prepare_for_mongo(update_data)
        
        await db.products.update_one({"id": product_id}, {"$set": update_data})
        
        updated_product = await db.products.find_one({"id": product_id})
        updated_product = parse_from_mongo(updated_product)
        return Product(**updated_product)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update product: {str(e)}")

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, current_user: dict = Depends(get_current_user)):
    """Delete a product"""
    try:
        existing_product = await db.products.find_one({"id": product_id})
        if not existing_product:
            raise HTTPException(status_code=404, detail="Product not found")
        
        await db.products.delete_one({"id": product_id})
        return {"message": "Product deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete product: {str(e)}")

# Transaction Routes
@api_router.post("/transactions", response_model=Transaction)
async def create_transaction(transaction_data: TransactionCreate, current_user: dict = Depends(get_current_user)):
    """Create new transaction"""
    try:
        # Calculate totals
        subtotal = sum(item.total_price for item in transaction_data.items)
        total_amount = subtotal - transaction_data.discount + transaction_data.tax
        change_amount = transaction_data.payment_amount - total_amount
        
        if change_amount < 0:
            raise HTTPException(status_code=400, detail="Insufficient payment amount")
        
        # Generate transaction number
        today = datetime.now().strftime("%Y%m%d")
        count = await db.transactions.count_documents({
            "transaction_date": {
                "$gte": datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            }
        })
        transaction_number = f"TRX{today}{count + 1:04d}"
        
        # Get customer name if provided
        customer_name = None
        if transaction_data.customer_id:
            customer = await db.customers.find_one({"id": transaction_data.customer_id})
            if customer:
                customer_name = customer["name"]
                # Update customer stats
                await db.customers.update_one(
                    {"id": transaction_data.customer_id},
                    {
                        "$inc": {
                            "total_purchases": total_amount,
                            "visit_count": 1
                        }
                    }
                )
        
        # Update product stock
        for item in transaction_data.items:
            await db.products.update_one(
                {"id": item.product_id},
                {"$inc": {"stock": -item.quantity}}
            )
        
        # Create transaction
        transaction = Transaction(
            transaction_number=transaction_number,
            customer_id=transaction_data.customer_id,
            customer_name=customer_name,
            cashier_id=current_user["id"],
            cashier_name=current_user["full_name"],
            items=transaction_data.items,
            subtotal=subtotal,
            discount=transaction_data.discount,
            tax=transaction_data.tax,
            total_amount=total_amount,
            payment_method=transaction_data.payment_method,
            payment_amount=transaction_data.payment_amount,
            change_amount=change_amount
        )
        
        transaction_dict = prepare_for_mongo(transaction.dict())
        await db.transactions.insert_one(transaction_dict)
        
        return transaction
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Failed to create transaction: {str(e)}")

@api_router.get("/transactions", response_model=List[Transaction])
async def get_transactions(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    cashier_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(get_current_user)
):
    """Get transactions with optional filtering"""
    try:
        query = {}
        
        # Date filtering
        if start_date or end_date:
            date_query = {}
            if start_date:
                date_query["$gte"] = datetime.fromisoformat(start_date)
            if end_date:
                date_query["$lte"] = datetime.fromisoformat(end_date)
            query["transaction_date"] = date_query
        
        # Cashier filtering
        if cashier_id:
            query["cashier_id"] = cashier_id
        
        cursor = db.transactions.find(query).skip(skip).limit(limit).sort("transaction_date", -1)
        transactions = await cursor.to_list(length=limit)
        transactions = [parse_from_mongo(transaction) for transaction in transactions]
        return [Transaction(**transaction) for transaction in transactions]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch transactions: {str(e)}")

# Analytics Routes
@api_router.get("/analytics/dashboard")
async def get_dashboard_analytics(current_user: dict = Depends(get_current_user)):
    """Get dashboard analytics"""
    try:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        week_ago = today - timedelta(days=7)
        month_ago = today - timedelta(days=30)
        
        # Today's sales
        today_sales = await db.transactions.aggregate([
            {"$match": {"transaction_date": {"$gte": today}}},
            {"$group": {
                "_id": None,
                "total_sales": {"$sum": "$total_amount"},
                "total_transactions": {"$sum": 1}
            }}
        ]).to_list(1)
        
        # This week's sales
        week_sales = await db.transactions.aggregate([
            {"$match": {"transaction_date": {"$gte": week_ago}}},
            {"$group": {
                "_id": None,
                "total_sales": {"$sum": "$total_amount"},
                "total_transactions": {"$sum": 1}
            }}
        ]).to_list(1)
        
        # This month's sales  
        month_sales = await db.transactions.aggregate([
            {"$match": {"transaction_date": {"$gte": month_ago}}},
            {"$group": {
                "_id": None,
                "total_sales": {"$sum": "$total_amount"},
                "total_transactions": {"$sum": 1}
            }}
        ]).to_list(1)
        
        # Low stock products
        low_stock = await db.products.find({"stock": {"$lte": 10}}).to_list(10)
        
        # Top selling products (this month)
        top_products = await db.transactions.aggregate([
            {"$match": {"transaction_date": {"$gte": month_ago}}},
            {"$unwind": "$items"},
            {"$group": {
                "_id": "$items.product_id",
                "product_name": {"$first": "$items.product_name"},
                "total_quantity": {"$sum": "$items.quantity"},
                "total_revenue": {"$sum": "$items.total_price"}
            }},
            {"$sort": {"total_quantity": -1}},
            {"$limit": 5}
        ]).to_list(5)
        
        return {
            "today": {
                "sales": today_sales[0]["total_sales"] if today_sales else 0,
                "transactions": today_sales[0]["total_transactions"] if today_sales else 0
            },
            "week": {
                "sales": week_sales[0]["total_sales"] if week_sales else 0,
                "transactions": week_sales[0]["total_transactions"] if week_sales else 0
            },
            "month": {
                "sales": month_sales[0]["total_sales"] if month_sales else 0,
                "transactions": month_sales[0]["total_transactions"] if month_sales else 0
            },
            "low_stock_products": len(low_stock),
            "top_products": top_products
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch analytics: {str(e)}")

# Utility Routes
@api_router.get("/products/categories/list")
async def get_categories(current_user: dict = Depends(get_current_user)):
    """Get all unique categories"""
    try:
        categories = await db.products.distinct("category")
        return {"categories": categories}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch categories: {str(e)}")

@api_router.get("/")
async def root():
    return {"message": "POS System API is running"}

@api_router.get("/health")
async def health_check():
    try:
        await db.products.find_one()
        return {"status": "healthy", "database": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "database": "disconnected", "error": str(e)}

# Create default admin user on startup
@app.on_event("startup")
async def create_default_admin():
    """Create default admin user if not exists"""
    try:
        admin_exists = await db.users.find_one({"username": "admin"})
        if not admin_exists:
            admin_user = User(
                username="admin",
                email="admin@pos.com",
                full_name="Administrator",
                role=UserRole.ADMIN
            )
            admin_dict = admin_user.dict()
            admin_dict["password_hash"] = hash_password("admin123")
            admin_dict = prepare_for_mongo(admin_dict)
            await db.users.insert_one(admin_dict)
            print("✅ Default admin user created: admin/admin123")
    except Exception as e:
        print(f"❌ Failed to create default admin: {e}")

# Include router
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()