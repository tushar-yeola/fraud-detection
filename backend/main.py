from fastapi import FastAPI, UploadFile, File, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
import pandas as pd
import io
import uuid
from datetime import datetime

from models.db import init_db, get_db, Transaction
from api.transactions import router as tx_router
from api.dashboard import router as dashboard_router
from api.analytics import router as analytics_router
from api.alerts import router as alerts_router
from ml.predict import predict_transaction, get_metrics

app = FastAPI(
    title="Fraud Detection API",
    description="Banking transaction fraud detection system",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(tx_router)
app.include_router(dashboard_router)
app.include_router(analytics_router)
app.include_router(alerts_router)


@app.on_event("startup")
def startup():
    init_db()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "fraud-detection-api"}


@app.get("/api/model/info")
def model_info():
    try:
        return get_metrics()
    except Exception as e:
        return {"error": str(e), "message": "Model not trained yet. Run ml/train.py first."}


@app.post("/api/predict/batch")
async def batch_predict(file: UploadFile = File(...), db: Session = Depends(get_db)):
    contents = await file.read()
    try:
        df = pd.read_csv(io.StringIO(contents.decode('utf-8')))
    except Exception as e:
        return {"error": f"Could not parse CSV: {e}"}

    results = []
    for _, row in df.iterrows():
        raw = row.to_dict()
        try:
            pred = predict_transaction(raw)
        except Exception as e:
            pred = {"is_fraud": False, "fraud_probability": 0.0, "risk_level": "LOW", "error": str(e)}

        tx_date = datetime.utcnow()
        if 'TransactionDate' in raw:
            try:
                tx_date = pd.to_datetime(raw['TransactionDate'])
            except Exception:
                pass

        db_tx = Transaction(
            transaction_id=str(raw.get('TransactionID', uuid.uuid4())),
            account_id=str(raw.get('AccountID', 'UNKNOWN')),
            amount=float(raw.get('TransactionAmount', 0)),
            transaction_type=str(raw.get('TransactionType', 'Unknown')),
            location=str(raw.get('Location', 'Unknown')),
            channel=str(raw.get('Channel', 'Unknown')),
            merchant_id=str(raw.get('MerchantID', 'Unknown')),
            customer_age=int(raw.get('CustomerAge', 0)),
            customer_occupation=str(raw.get('CustomerOccupation', 'Unknown')),
            account_balance=float(raw.get('AccountBalance', 0)),
            transaction_duration=int(raw.get('TransactionDuration', 0)),
            login_attempts=int(raw.get('LoginAttempts', 1)),
            transaction_date=tx_date,
            is_fraud=pred['is_fraud'],
            fraud_probability=pred['fraud_probability'],
            risk_level=pred['risk_level'],
        )
        try:
            db.add(db_tx)
            db.commit()
        except Exception:
            db.rollback()

        results.append({
            "row": raw.get('TransactionID', 'N/A'),
            **pred
        })

    fraud_count = sum(1 for r in results if r['is_fraud'])
    return {
        "total": len(results),
        "fraud_detected": fraud_count,
        "fraud_rate": round(fraud_count / len(results) * 100, 2) if results else 0,
        "results": results
    }
