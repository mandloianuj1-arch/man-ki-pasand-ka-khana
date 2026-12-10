# Mann Ki Pasand Ka Khana - Restaurant Management System

## Run with Razorpay + Cash on Delivery

1. Install Python 3.8 or newer.
2. Open Command Prompt in this project folder.
3. Install the Razorpay SDK: `python -m pip install -r requirements.txt`
4. Set the two environment variables `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` using your Razorpay **Test Mode** API keys. Do not paste secrets into HTML or share them in chat.
   - Windows CMD (for this CMD window only):
     `set RAZORPAY_KEY_ID=rzp_test_your_key_id`
     `set RAZORPAY_KEY_SECRET=your_test_key_secret`
5. Start the server: `python server.py`
6. Customer site: http://localhost:8000
7. Admin panel: http://localhost:8000/admin (demo login: admin / admin123)

## Payment flow
- COD orders are placed directly and show Pay on delivery. When admin marks a COD order Delivered, its payment status changes to Paid.
- Online orders use Razorpay Standard Checkout. The server creates the Razorpay Order and verifies the returned signature and captured payment before marking the order Paid.
- Keep Test Mode enabled until end-to-end testing is complete. For live payments, switch to Live Mode and use Live API keys only after completing Razorpay's activation/KYC requirements.

## Important
- This project uses Python's built-in `http.server` and SQLite, not Flask.
- The current demo admin credentials should be changed before public deployment.
- For production, deploy over HTTPS, keep keys in environment variables, configure Razorpay webhooks (`payment.captured`, `payment.failed`, `order.paid`) and verify webhook signatures.
- The project does not include a public webhook URL because it is currently run locally.
