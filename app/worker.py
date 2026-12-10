import time, logging
from app.core.database import SessionLocal, Base, engine
from app.core.config import settings
from app.models import entities  # noqa
from app.models.entities import Project, Order, DiscountCode, Payment
from app.services.billing import bill_project

logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
def expire_pending_orders(db):
    from datetime import datetime, timezone
    now=datetime.now(timezone.utc)
    expired=db.query(Order).filter(Order.status=="pending",Order.expires_at<now).all()
    for order in expired:
        order.status="expired"
        if order.discount_code:
            discount=db.query(DiscountCode).filter_by(code=order.discount_code).with_for_update().first()
            if discount: discount.reserved_count=max(0,discount.reserved_count-1)
        for payment in db.query(Payment).filter_by(order_id=order.id,status="pending").all():
            payment.status="expired"
    if expired: db.commit()

def run_once():
    db=SessionLocal()
    try:
        expire_pending_orders(db)
        projects=db.query(Project).filter(Project.status=="running",Project.container_id!="").all()
        from app.services.runner import is_container_running
        for project in projects:
            try:
                if not is_container_running(project.container_id):
                    project.status="failed";db.commit();continue
                bill_project(db,project)
            except Exception:
                logging.exception("Could not meter project id=%s",project.id)
                db.rollback()
    finally: db.close()
def main():
    Base.metadata.create_all(bind=engine)
    logging.info("NexoRun usage worker started")
    while True:
        run_once();time.sleep(max(15,settings.usage_interval_seconds))
if __name__=="__main__": main()
