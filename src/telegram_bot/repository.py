from datetime import datetime
import re

from sqlalchemy import insert, select, update, func, or_
from sqlalchemy.orm import joinedload

from src.config import settings
from src.db import async_session
from src.logger_config import setup_logger
from src.payments.models import Payment, PaymentStatus
from src.telegram_bot.models import User, Consultation, ConsultationType, Service, SupportRequest, Promocode, UserPromocode

logger = setup_logger('repository', 'telegram', 'repository.log')

class TelegramBotRepository:
    @classmethod
    async def get_user(cls, telegram_id: int):
        async with async_session() as session:
            logger.debug(f"Получение пользователя, входные данные: {telegram_id}")

            query = select(User).filter_by(telegram_id=telegram_id)
            result = await session.execute(query)
            user = result.scalar_one_or_none()

            if user:
                logger.debug(f"Пользователь получен, данные: {user.id}, {user.phone_number}")

            else:
                logger.warning(f"Пользователя с TG_ID {telegram_id} не удалось получить")

            return user

    @classmethod
    async def register_user(cls, telegram_id: int, username: str, date_of_birth: str, phone_number: str):
        async with async_session() as session:
            logger.debug(f"Регситрация пользователя с TG_ID {telegram_id}")

            stmt = insert(User).values(
                telegram_id=telegram_id,
                username=username,
                date_of_birth=date_of_birth,
                phone_number=phone_number
            ).returning(User.id)

            result = await session.execute(stmt)
            await session.commit()

            user_id = result.scalar_one()
            return user_id

    @classmethod
    async def update_free_consultation_status(cls, telegram_id: int):
        async with async_session() as session:
            logger.debug(f"Изменение статуса has_free_consultation для пользователя TG_ID {telegram_id}")

            stmt = update(User).values(has_free_consultation=True).filter_by(telegram_id=telegram_id)
            await session.execute(stmt)
            await session.commit()

            logger.debug(f"Статус для пользователя TG_ID {telegram_id} успешно изменен")

class ConsultationRepository:
    @classmethod
    async def get_consultation_list(cls):
        async with async_session() as session:
            logger.debug(f"Получение списка консультации")

            query = select(
                User.id,
                User.username,
                User.phone_number,
                User.date_of_birth,
                Consultation.id.label("consultation_id"),
                Consultation.is_viewed,
                Consultation.created_at,
            ).join(Consultation, User.id == Consultation.user_id).order_by(Consultation.is_viewed.asc(), Consultation.created_at.desc()).limit(10)

            result = await session.execute(query)
            rows = result.all()

            return rows

    @classmethod
    async def get_consultation_list_by_user(cls, user_id: int):
        async with async_session() as session:
            query = select(
                Consultation.id.label("consultation_id"),
                Consultation.service_name,
                Consultation.type,
                Consultation.created_at,
                Consultation.is_viewed,
                Payment.status.label("payment_status"),
                Payment.amount,
                Payment.paid_at,
            ).outerjoin(
                Payment,
                Consultation.payment_id == Payment.id
            ).where(
                Consultation.user_id == user_id
            ).order_by(
                Consultation.created_at.desc()
            )

            result = await session.execute(query)
            rows = result.all()
            return rows

    @classmethod
    async def get_free_consultations_list(cls):
        async with async_session() as session:
            query = select(
                User.id,
                User.username,
                User.phone_number,
                User.date_of_birth,
                Consultation.id.label("consultation_id"),
                Consultation.is_viewed,
                Consultation.created_at,
            ).join(Consultation, User.id == Consultation.user_id) \
                .where(Consultation.type == ConsultationType.FREE) \
                .order_by(Consultation.is_viewed.asc(), Consultation.created_at.desc())

            result = await session.execute(query)
            return result.all()

    @classmethod
    async def get_paid_consultations_list(cls):
        async with async_session() as session:
            query = select(
                User.id,
                User.username,
                User.phone_number,
                User.date_of_birth,
                Consultation.id.label("consultation_id"),
                Consultation.is_viewed,
                Consultation.created_at,
                Consultation.service_name,
                Payment.status.label("payment_status"),
            ).join(Consultation, User.id == Consultation.user_id) \
                .outerjoin(Payment, Consultation.payment_id == Payment.id) \
                .where(Consultation.type == ConsultationType.PAID, Payment.status == PaymentStatus.succeeded) \
                .order_by(Consultation.is_viewed.asc(), Consultation.created_at.desc())

            result = await session.execute(query)
            return result.all()

    @classmethod
    async def get_unviewed_consultation_list(cls, type: ConsultationType):
        async with async_session() as session:
            query = select(
                User.id,
                User.username,
                User.phone_number,
                User.date_of_birth,
                Consultation.id.label("consultation_id"),
                Consultation.is_viewed,
                Consultation.created_at,
            ).join(Consultation, User.id == Consultation.user_id).order_by(Consultation.is_viewed.asc(),Consultation.created_at.desc()).where(Consultation.type == type, Consultation.is_viewed == False).limit(10)

            result = await session.execute(query)
            rows = result.all()

            return rows

    @classmethod
    async def get_by_id_with_user(cls, consultation_id: int):
        async with async_session() as session:
            result = await session.execute(
                select(Consultation)
                .options(joinedload(Consultation.user))
                .where(Consultation.id == consultation_id)
            )
            return result.scalar_one_or_none()

    @classmethod
    async def mark_as_viewed(cls, consultation_id: int):
        async with async_session() as session:
            await session.execute(
                update(Consultation).where(Consultation.id == consultation_id).values(is_viewed=True)
            )
            await session.commit()

    @classmethod
    async def create_consultation(cls, user_id: int, service_id: int, pay_id: int, service_name: str, type: ConsultationType = ConsultationType.FREE):
        async with async_session() as session:
            logger.debug(f"Запись на консультацию для пользователя ID {user_id}")

            stmt = insert(Consultation).values(user_id=user_id, service_id=service_id, payment_id=pay_id, service_name=service_name, type=type).returning(Consultation.id)

            result = await session.execute(stmt)
            await session.commit()

            consultation_id = result.scalar_one()
            logger.debug(f"Консультация создана, ID: {consultation_id}")

            return consultation_id

    @classmethod
    async def update_status(cls, consultation_id: int, payment_id: str):
        async with async_session() as session:
            logger.debug(f"Обновление статуса для консультации ID {consultation_id}")

            await session.execute(
                update(Consultation)
                .where(Consultation.id == consultation_id)
                .values(
                    payment_id=payment_id
                )
            )
            await session.commit()

class ServiceRepository:
    @classmethod
    async def get_services_list_by_admin(cls):
        async with async_session() as session:
            logger.debug("Получение списка платных консультаций для администратора")
            query = select(Service).filter_by(is_canceled=False).order_by(Service.created_at)

            result = await session.execute(query)
            services = result.scalars().all()

            return services

    @classmethod
    async def get_services_for_user(cls, user_id: int):
        async with async_session() as session:
            regular_query = (
                select(Service)
                .filter(
                    or_(Service.is_canceled.is_(False), Service.is_canceled.is_(None)),
                    or_(Service.is_exclusive.is_(False), Service.is_exclusive.is_(None))
                )
                .order_by(Service.price.asc())
            )
            regular_result = await session.execute(regular_query)
            regular_services = regular_result.scalars().all()

            exclusive_query = (
                select(Service)
                .join(Promocode, Promocode.service_id == Service.id)
                .join(UserPromocode, UserPromocode.promocode_id == Promocode.id)
                .filter(
                    UserPromocode.user_id == user_id,
                    Service.is_canceled == False,
                    Service.is_exclusive == True
                )
            )
            exclusive_result = await session.execute(exclusive_query)
            exclusive_services = exclusive_result.scalars().all()

            all_services = {s.id: s for s in regular_services}
            for s in exclusive_services:
                all_services[s.id] = s

            return list(all_services.values())

    @classmethod
    async def get_services_list(cls):
        async with async_session() as session:
            logger.debug("Получение списка платных консультаций для пользователя")
            query = select(Service) .filter(
                    or_(Service.is_canceled.is_(False), Service.is_canceled.is_(None)),
                    or_(Service.is_exclusive.is_(False), Service.is_exclusive.is_(None))
                ).order_by(Service.price.asc())

            result = await session.execute(query)
            services = result.scalars().all()

            return services

    @classmethod
    async def get_services_exclusive_list(cls):
        async with async_session() as session:
            logger.debug("Получение списка платных специальных консультаций для админа")

            query = select(Service).filter_by(is_canceled=False, is_exclusive=True).order_by(Service.created_at.asc())
            result = await session.execute(query)
            ex_services = result.scalars().all()

            return ex_services

    @classmethod
    async def get_service_by_id(cls, service_id: int):
        async with async_session() as session:
            logger.debug(f"Получение конкретной платной консультации, входные данные ID {service_id}")
            query = select(Service).filter_by(id=service_id)

            result = await session.execute(query)
            service = result.scalar_one_or_none()

            return service

    @classmethod
    async def create_service(cls, name: str,  price: int, description: str = None, is_donat: bool = False, is_exclusive: bool = False):
        async with async_session() as session:
            logger.debug(f"Создание новой платной консультации")
            stmt = insert(Service).values(name=name, price=price, description=description, is_donat=is_donat, is_exclusive=is_exclusive)

            await session.execute(stmt)
            await session.commit()

    @classmethod
    async def update_service(cls, service_id: int, name: str, price: int):
        async with async_session() as session:
            logger.debug(f"Обновление платной консультации")
            stmt = update(Service).filter_by(id=service_id).values(name=name, price=price)

            await session.execute(stmt)
            await session.commit()

    @classmethod
    async def delete_service(cls, service_id: int):
        async with async_session() as session:
            logger.debug(f"Удаление платной консультации, входные данные: SERV_ID {service_id}")
            stmt = update(Service).values(is_canceled=True).filter_by(id=service_id)

            await session.execute(stmt)
            await session.commit()

class AdminRepository:
    ADMIN_IDS=[677239271, 8177043133]

    @classmethod
    async def is_admin(cls, admin_id: int):
        return admin_id in cls.ADMIN_IDS

    @classmethod
    async def get_admin_ids(cls) -> list[int]:
        return cls.ADMIN_IDS

class StatisticsAdmin:
    @classmethod
    async def count_paid_consultations(cls):
        async with async_session() as session:
            result = await session.execute(
                select(func.count()).where(Consultation.type == ConsultationType.PAID)
            )
            return result.scalar()

    @classmethod
    async def count_free_consultations(cls):
        async with async_session() as session:
            result = await session.execute(
                select(func.count()).where(Consultation.type == ConsultationType.FREE)
            )
            return result.scalar()

    @classmethod
    async def count_paid_consultations_today(cls):
        async with async_session() as session:
            today = datetime.utcnow().date()
            result = await session.execute(
                select(func.count())
                .where(
                    Consultation.type == ConsultationType.PAID,
                    func.date(Consultation.created_at) == today
                )
            )
            return result.scalar()

    @classmethod
    async def count_free_consultations_today(cls):
        async with async_session() as session:
            today = datetime.utcnow().date()
            result = await session.execute(
                select(func.count())
                .where(
                    Consultation.type == ConsultationType.FREE,
                    func.date(Consultation.created_at) == today
                )
            )
            return result.scalar()

    @classmethod
    async def count_unviewed(cls):
        async with async_session() as session:
            result = await session.execute(
                select(func.count()).where(Consultation.is_viewed == False)
            )
            return result.scalar()

    @classmethod
    async def count_paid_statuses(cls):
        async with async_session() as session:
            result = await session.execute(
                select(Payment.status, func.count())
                .group_by(Payment.status)
            )
            return {status.value: count for status, count in result.all()}

    @classmethod
    async def count_users(cls):
        async with async_session() as session:
            result = await session.execute(select(func.count()).select_from(User))
            return result.scalar()

class PromocodeRepository:
    @classmethod
    async def get_exclusive_link_by_service_id(cls, service_id: int):
        async with async_session() as session:
            logger.debug(f"Получение ссылки для услуги {service_id}")

            query = select(Promocode).filter_by(service_id=service_id)
            result = await session.execute(query)
            return result.scalar_one_or_none()

    @classmethod
    async def get_exclusive_link_by_code(cls, promo: str):
        async with async_session() as session:
            logger.debug(f"Получение промокода с {promo}")

            query = select(Promocode).filter_by(code=promo)
            result = await session.execute(query)
            return result.scalar_one_or_none()

    @classmethod
    async def create_exclusive_link(cls, service_id: int):
        async with async_session() as session:
            logger.debug(f"Создание ссылки для услуги {service_id}")

            link = f"{settings.BOT_LINK}?start=promo_by_{service_id}"
            stmt = insert(Promocode).values(link=link, code=f"promo_by_{service_id}", service_id=service_id)
            await session.execute(stmt)
            await session.commit()
            return link

    @classmethod
    async def get_user_promo_by_user_id(cls, user_id: int, promocode_id: int):
        async with async_session() as session:
            logger.debug(f"Получение пользователя {user_id} с промо {promocode_id}")
            query = select(UserPromocode).filter_by(user_id=user_id, promocode_id=promocode_id)
            promo = await session.execute(query)
            return promo.scalar_one_or_none()

    @classmethod
    async def add_user_by_promo(cls, user_id: int, promocode_id: int):
        async with async_session() as session:
            logger.debug(f"Сохранение пользователя {user_id} с промо {promocode_id}")

            stmt = insert(UserPromocode).values(user_id=user_id, promocode_id=promocode_id)
            await session.execute(stmt)
            await session.commit()


class SupportRepository:
    @classmethod
    async def create(cls, user_id: int, message: str) -> SupportRequest:
        logger.info(f"Создание обращения в поддержку от пользователя ID {user_id}")
        logger.debug(f"Текст сообщения: {message[:50]}...")

        async with async_session() as session:
            support_request = SupportRequest(
                user_id=user_id,
                message=message,
                is_viewed=False
            )
            session.add(support_request)
            await session.commit()
            await session.refresh(support_request)

            logger.info(f"Обращение создано, ID: {support_request.id}")
            return support_request

    @classmethod
    async def get_all(cls, limit: int = 20):
        logger.debug(f"Получение списка обращений в поддержку (лимит: {limit})")

        async with async_session() as session:
            result = await session.execute(
                select(SupportRequest)
                .options(joinedload(SupportRequest.user))
                .order_by(SupportRequest.created_at.desc())
                .limit(limit)
            )
            requests = result.scalars().all()
            logger.debug(f"Найдено обращений: {len(requests)}")
            return requests

    @classmethod
    async def get_all_with_users(cls, limit: int = 20):
        logger.debug(f"Получение всех обращений с пользователями (лимит: {limit})")

        async with async_session() as session:
            result = await session.execute(
                select(SupportRequest)
                .options(joinedload(SupportRequest.user))
                .order_by(SupportRequest.is_viewed.asc(), SupportRequest.created_at.desc())
                .limit(limit)
            )
            return result.scalars().all()

    @classmethod
    async def get_unviewed(cls, limit: int = 20):
        """Получить только непросмотренные обращения"""
        logger.debug(f"Получение непросмотренных обращений (лимит: {limit})")

        async with async_session() as session:
            result = await session.execute(
                select(SupportRequest)
                .options(joinedload(SupportRequest.user))
                .where(SupportRequest.is_viewed == False)
                .order_by(SupportRequest.created_at.desc())
                .limit(limit)
            )
            requests = result.scalars().all()
            logger.debug(f"Найдено непросмотренных обращений: {len(requests)}")
            return requests

    @classmethod
    async def get_by_id(cls, support_id: int):
        logger.debug(f"Получение обращения по ID: {support_id}")

        async with async_session() as session:
            result = await session.execute(
                select(SupportRequest)
                .options(joinedload(SupportRequest.user))
                .where(SupportRequest.id == support_id)
            )
            request = result.scalar_one_or_none()
            if request:
                logger.debug(f"Обращение найдено, просмотрено: {request.is_viewed}")
            else:
                logger.warning(f"Обращение с ID {support_id} не найдено")
            return request

    @classmethod
    async def mark_as_viewed(cls, support_id: int):
        """Отметить обращение как просмотренное"""
        logger.info(f"Отметка обращения ID {support_id} как просмотренного")

        async with async_session() as session:
            await session.execute(
                update(SupportRequest)
                .where(SupportRequest.id == support_id)
                .values(is_viewed=True)
            )
            await session.commit()
            logger.info(f"Обращение ID {support_id} отмечено как просмотренное")

class Validation:
    @classmethod
    def validate_name(cls, name: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z]+", name))

    @classmethod
    def validate_date(cls, date_str: str) -> bool:
        try:
            datetime.strptime(date_str, "%d.%m.%Y")
            return True
        except ValueError:
            return False

    @classmethod
    def validate_phone(cls, phone: str) -> bool:
        return bool(re.fullmatch(r"\+7\d{10}", phone))

    @classmethod
    def format_phone_or_username(cls, value: str) -> str:
        if not value:
            return "Не указан"

        # noinspection RegExpRedundantEscape
        if re.match(r'^[\d\s\+\-\(\)]+$', value.strip()):
            return value.strip()

        username = value.strip()
        return f'<a href="https://t.me/{username}">{username}</a>'
