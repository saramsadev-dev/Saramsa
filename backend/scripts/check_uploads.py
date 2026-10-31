import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

# This script lives in backend/scripts/, so backend/ has to go on sys.path
# explicitly (settings load from backend/.env via apis.config on import).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from apis.db import session_scope  # noqa: E402
from authentication.models import UserAccount as User  # noqa: E402
from feedback_analysis.models import Insight  # noqa: E402

# Find user
target_email = 'lathumahi24@gmail.com'
with session_scope() as s:
    user = s.scalars(select(User).where(User.email == target_email)).first()

print(f"Looking for: {target_email}")
print(f"User: {user.email if user else 'Not found'}")
print(f"User ID: {user.id if user else 'N/A'}")

if user:
    # Get recent insights (analyses)
    with session_scope() as s:
        insights = list(s.scalars(
            select(Insight).where(Insight.user_id == user.id).order_by(Insight.created_at.desc()).limit(10)
        ))
    print(f"\n📋 Recent analyses ({len(insights)}):")
    for ins in insights:
        print(f"  ✅ {str(ins.id)[:30]}... | {ins.created_at.strftime('%Y-%m-%d %H:%M')} | Status: {getattr(ins, 'status', 'n/a')}")

    # Get today's uploads (local calendar day)
    start = datetime.combine(datetime.now().date(), dtime.min).astimezone()
    with session_scope() as s:
        today_insights = list(s.scalars(
            select(Insight)
            .where(Insight.user_id == user.id,
                   Insight.created_at >= start,
                   Insight.created_at < start + timedelta(days=1))
            .order_by(Insight.created_at.desc())
        ))

    print(f"\n🆕 Today's uploads ({len(today_insights)}):")
    for ins in today_insights:
        print(f"  ✅ {str(ins.id)[:30]}... | {ins.created_at.strftime('%H:%M:%S')} | Status: {getattr(ins, 'status', 'n/a')}")
else:
    print("\n❌ User not found in database!")
