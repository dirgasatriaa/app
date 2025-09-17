import requests
import sys
import json
from datetime import datetime, timedelta
import uuid

class POSBackendTester:
    def __init__(self, base_url="https://minimalist-cashier.preview.emergentagent.com"):
        self.base_url = base_url
        self.api_url = f"{base_url}/api"
        self.token = None
        self.tests_run = 0
        self.tests_passed = 0
        self.created_products = []
        self.created_customers = []
        self.created_transactions = []

    def log_test(self, name, success, details=""):
        """Log test results"""
        self.tests_run += 1
        if success:
            self.tests_passed += 1
            print(f"✅ {name} - PASSED {details}")
        else:
            print(f"❌ {name} - FAILED {details}")

    def make_request(self, method, endpoint, data=None, expected_status=200):
        """Make HTTP request with proper headers"""
        url = f"{self.api_url}/{endpoint}"
        headers = {'Content-Type': 'application/json'}
        
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'

        try:
            if method == 'GET':
                response = requests.get(url, headers=headers, timeout=10)
            elif method == 'POST':
                response = requests.post(url, json=data, headers=headers, timeout=10)
            elif method == 'PUT':
                response = requests.put(url, json=data, headers=headers, timeout=10)
            elif method == 'DELETE':
                response = requests.delete(url, headers=headers, timeout=10)
            
            success = response.status_code == expected_status
            return success, response
            
        except Exception as e:
            return False, str(e)

    def test_health_check(self):
        """Test basic health endpoints"""
        print("\n🔍 Testing Health Endpoints...")
        
        # Test root endpoint
        success, response = self.make_request('GET', '', expected_status=200)
        if success:
            self.log_test("Root endpoint", True, f"- {response.json().get('message', '')}")
        else:
            self.log_test("Root endpoint", False, f"- Status: {response.status_code if hasattr(response, 'status_code') else 'Connection Error'}")

        # Test health endpoint
        success, response = self.make_request('GET', 'health', expected_status=200)
        if success:
            health_data = response.json()
            self.log_test("Health check", True, f"- Status: {health_data.get('status')}, DB: {health_data.get('database')}")
        else:
            self.log_test("Health check", False, f"- Status: {response.status_code if hasattr(response, 'status_code') else 'Connection Error'}")

    def test_authentication(self):
        """Test authentication endpoints"""
        print("\n🔍 Testing Authentication...")
        
        # Test login with correct credentials
        login_data = {
            "username": "admin",
            "password": "admin123"
        }
        
        success, response = self.make_request('POST', 'auth/login', login_data, expected_status=200)
        if success:
            auth_data = response.json()
            self.token = auth_data.get('access_token')
            user_data = auth_data.get('user', {})
            self.log_test("Admin login", True, f"- User: {user_data.get('username')}, Role: {user_data.get('role')}")
        else:
            self.log_test("Admin login", False, f"- Status: {response.status_code if hasattr(response, 'status_code') else 'Connection Error'}")
            return False

        # Test get current user
        success, response = self.make_request('GET', 'auth/me', expected_status=200)
        if success:
            user_data = response.json()
            self.log_test("Get current user", True, f"- User: {user_data.get('full_name')}")
        else:
            self.log_test("Get current user", False, f"- Status: {response.status_code}")

        # Test login with wrong credentials
        wrong_login = {
            "username": "admin",
            "password": "wrongpassword"
        }
        success, response = self.make_request('POST', 'auth/login', wrong_login, expected_status=401)
        self.log_test("Invalid login rejection", success, "- Correctly rejected invalid credentials")

        return True

    def test_products(self):
        """Test product management endpoints"""
        print("\n🔍 Testing Product Management...")
        
        # Test get products (empty initially)
        success, response = self.make_request('GET', 'products', expected_status=200)
        if success:
            products = response.json()
            self.log_test("Get products", True, f"- Found {len(products)} products")
        else:
            self.log_test("Get products", False, f"- Status: {response.status_code}")

        # Test create product
        test_product = {
            "name": "Test Product 1",
            "price": 25000.0,
            "stock": 100,
            "category": "Electronics",
            "sku": f"TEST-{uuid.uuid4().hex[:8].upper()}",
            "barcode": f"123456789{datetime.now().strftime('%H%M%S')}",
            "description": "Test product for API testing"
        }
        
        success, response = self.make_request('POST', 'products', test_product, expected_status=200)
        if success:
            created_product = response.json()
            self.created_products.append(created_product['id'])
            self.log_test("Create product", True, f"- ID: {created_product['id']}")
        else:
            self.log_test("Create product", False, f"- Status: {response.status_code}")

        # Test get product by barcode
        if self.created_products:
            success, response = self.make_request('GET', f'products/search/{test_product["barcode"]}', expected_status=200)
            if success:
                found_product = response.json()
                self.log_test("Get product by barcode", True, f"- Found: {found_product['name']}")
            else:
                self.log_test("Get product by barcode", False, f"- Status: {response.status_code}")

        # Test update product
        if self.created_products:
            update_data = {
                "price": 30000.0,
                "stock": 150
            }
            success, response = self.make_request('PUT', f'products/{self.created_products[0]}', update_data, expected_status=200)
            if success:
                updated_product = response.json()
                self.log_test("Update product", True, f"- New price: {updated_product['price']}")
            else:
                self.log_test("Update product", False, f"- Status: {response.status_code}")

        # Test get categories
        success, response = self.make_request('GET', 'products/categories/list', expected_status=200)
        if success:
            categories_data = response.json()
            categories = categories_data.get('categories', [])
            self.log_test("Get categories", True, f"- Found {len(categories)} categories")
        else:
            self.log_test("Get categories", False, f"- Status: {response.status_code}")

    def test_customers(self):
        """Test customer management endpoints"""
        print("\n🔍 Testing Customer Management...")
        
        # Test create customer
        test_customer = {
            "name": "Test Customer",
            "email": "test@example.com",
            "phone": "081234567890",
            "address": "Test Address 123"
        }
        
        success, response = self.make_request('POST', 'customers', test_customer, expected_status=200)
        if success:
            created_customer = response.json()
            self.created_customers.append(created_customer['id'])
            self.log_test("Create customer", True, f"- ID: {created_customer['id']}")
        else:
            self.log_test("Create customer", False, f"- Status: {response.status_code}")

        # Test get customers
        success, response = self.make_request('GET', 'customers', expected_status=200)
        if success:
            customers = response.json()
            self.log_test("Get customers", True, f"- Found {len(customers)} customers")
        else:
            self.log_test("Get customers", False, f"- Status: {response.status_code}")

        # Test search customers
        success, response = self.make_request('GET', 'customers?search=Test', expected_status=200)
        if success:
            customers = response.json()
            self.log_test("Search customers", True, f"- Found {len(customers)} matching customers")
        else:
            self.log_test("Search customers", False, f"- Status: {response.status_code}")

    def test_transactions(self):
        """Test transaction endpoints"""
        print("\n🔍 Testing Transaction Management...")
        
        if not self.created_products:
            self.log_test("Create transaction", False, "- No products available for transaction")
            return

        # Test create transaction
        transaction_data = {
            "customer_id": self.created_customers[0] if self.created_customers else None,
            "items": [
                {
                    "product_id": self.created_products[0],
                    "product_name": "Test Product 1",
                    "quantity": 2,
                    "unit_price": 30000.0,
                    "total_price": 60000.0
                }
            ],
            "payment_method": "cash",
            "payment_amount": 70000.0,
            "discount": 0.0,
            "tax": 6000.0
        }
        
        success, response = self.make_request('POST', 'transactions', transaction_data, expected_status=200)
        if success:
            created_transaction = response.json()
            self.created_transactions.append(created_transaction['id'])
            self.log_test("Create transaction", True, f"- ID: {created_transaction['id']}, Total: {created_transaction['total_amount']}")
        else:
            self.log_test("Create transaction", False, f"- Status: {response.status_code}")

        # Test get transactions
        success, response = self.make_request('GET', 'transactions', expected_status=200)
        if success:
            transactions = response.json()
            self.log_test("Get transactions", True, f"- Found {len(transactions)} transactions")
        else:
            self.log_test("Get transactions", False, f"- Status: {response.status_code}")

    def test_analytics(self):
        """Test analytics endpoints"""
        print("\n🔍 Testing Analytics...")
        
        success, response = self.make_request('GET', 'analytics/dashboard', expected_status=200)
        if success:
            analytics = response.json()
            today_sales = analytics.get('today', {}).get('sales', 0)
            week_sales = analytics.get('week', {}).get('sales', 0)
            month_sales = analytics.get('month', {}).get('sales', 0)
            self.log_test("Dashboard analytics", True, f"- Today: {today_sales}, Week: {week_sales}, Month: {month_sales}")
        else:
            self.log_test("Dashboard analytics", False, f"- Status: {response.status_code}")

    def cleanup(self):
        """Clean up created test data"""
        print("\n🧹 Cleaning up test data...")
        
        # Delete created products
        for product_id in self.created_products:
            success, response = self.make_request('DELETE', f'products/{product_id}', expected_status=200)
            if success:
                print(f"✅ Deleted product {product_id}")
            else:
                print(f"❌ Failed to delete product {product_id}")

    def run_all_tests(self):
        """Run all backend tests"""
        print("🚀 Starting POS Backend API Tests")
        print(f"🌐 Testing against: {self.base_url}")
        print("=" * 60)
        
        # Run tests in order
        self.test_health_check()
        
        if not self.test_authentication():
            print("❌ Authentication failed - stopping tests")
            return False
            
        self.test_products()
        self.test_customers()
        self.test_transactions()
        self.test_analytics()
        
        # Cleanup
        self.cleanup()
        
        # Print summary
        print("\n" + "=" * 60)
        print(f"📊 Test Summary: {self.tests_passed}/{self.tests_run} tests passed")
        
        if self.tests_passed == self.tests_run:
            print("🎉 All tests passed!")
            return True
        else:
            print(f"⚠️  {self.tests_run - self.tests_passed} tests failed")
            return False

def main():
    tester = POSBackendTester()
    success = tester.run_all_tests()
    return 0 if success else 1

if __name__ == "__main__":
    sys.exit(main())