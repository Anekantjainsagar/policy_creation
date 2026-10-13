"""
Compliance Platform — FastAPI Backend
Simplified version for Python 3.14 compatibility
"""

import logging
import os
import sys
import atexit

# ─── Configure logging BEFORE any imports ───────────────────────────────────

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Create console handler with detailed formatting
log_format = '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'
logging.basicConfig(
    level=logging.INFO,
    format=log_format,
    handlers=[logging.StreamHandler(sys.stdout)]
)

# Silence noisy loggers
logging.getLogger("urllib3").setLevel(logging.ERROR)
logging.getLogger("asyncio").setLevel(logging.ERROR)
logging.getLogger("httpx").setLevel(logging.ERROR)
logging.getLogger("LiteLLM").setLevel(logging.ERROR)

# Create logger for this module
logger = logging.getLogger(__name__)
logger.info("="*80)
logger.info("🚀 Compliance Intelligence Platform - Starting Up")
logger.info("="*80)

from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from contextlib import asynccontextmanager
import asyncio
import io
from datetime import datetime, timedelta
from typing import Optional, List
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy.orm import Session as DBSession
from sqlalchemy import desc
from docx.shared import RGBColor

from config.frameworks import FRAMEWORKS, get_all_frameworks
from config.llm_config import get_llm_with_fallback, get_rotation_info, TAVILY_API_KEY
from config.dependencies import (
    get_current_user,
    get_request_context,
    require_admin,
    require_write_access,
    require_read_access,
)
from config.auth import create_access_token, create_refresh_token, hash_password, decode_token, verify_password
from models.schemas import SystemStatus, PersonalizationChatRequest, PersonalizationChatResponse
from models.auth_schemas import UserCreate, UserLogin, TokenResponse, PasswordChange, UserResponse
from db.database import init_db, get_db, SessionLocal
from db import crud, auth_crud
from db.models import Session, Organization, User, UserRole
from agents.org_profiler import profile_organization
from agents.policy_generator import generate_policies, POLICY_TYPES as POLICY_TYPE_DEFS
from agents.procedure_generator import generate_procedures, PROCEDURE_TYPES as PROCEDURE_TYPE_DEFS
from agents.policy_consolidator import consolidate_policies
from export.docx_builder import build_compliance_docx

# ─── App Setup ────────────────────────────────────────────────────────────────

executor = ThreadPoolExecutor(max_workers=10)

# Global flag for graceful shutdown
_is_shutting_down = False

def _graceful_shutdown():
    """Perform graceful shutdown of executor and cleanup."""
    global _is_shutting_down
    _is_shutting_down = True
    logger.info("🛑 Shutting down thread pool executor...")
    try:
        executor.shutdown(wait=False)  # non-blocking so uvicorn can exit cleanly
        logger.info("✓ Thread pool executor shut down")
    except Exception as e:
        logger.warning(f"⚠️  Error during executor shutdown: {e}")

# Register atexit only — let uvicorn own SIGINT/SIGTERM
atexit.register(_graceful_shutdown)

def _run_pending_migrations(db: DBSession):
    """Run any pending database migrations."""
    from sqlalchemy import text
    
    try:
        # Migration 1: Add personalization_data column if it doesn't exist
        result = db.execute(
            text("""
            SELECT COUNT(*) 
            FROM pragma_table_info('sessions') 
            WHERE name='personalization_data'
            """)
        ).scalar()
        
        if result == 0:
            logger.info("Running migration: Adding personalization_data column...")
            db.execute(
                text("""
                ALTER TABLE sessions 
                ADD COLUMN personalization_data JSON DEFAULT '{}'
                """)
            )
            db.commit()
            logger.info("✓ Migration complete: personalization_data column added")
        else:
            logger.debug("✓ personalization_data column already exists")
        
        # Migration 2: Add master_policies table if it doesn't exist
        result = db.execute(
            text("""
            SELECT COUNT(*) FROM sqlite_master 
            WHERE type='table' AND name='master_policies'
            """)
        ).scalar()
        
        if result == 0:
            logger.info("Running migration: Creating master_policies table...")
            db.execute(text("""
                CREATE TABLE master_policies (
                    id              INTEGER PRIMARY KEY,
                    session_id      INTEGER NOT NULL,
                    master_policy_id VARCHAR(128) NOT NULL UNIQUE,
                    title           VARCHAR(512) NOT NULL,
                    version         VARCHAR(16) DEFAULT '1.0',
                    executive_summary TEXT,
                    aligned_frameworks JSON DEFAULT '[]',
                    consolidation_notes TEXT,
                    domains         JSON DEFAULT '[]',
                    compliance_matrix JSON DEFAULT '[]',
                    implementation_roadmap JSON DEFAULT '[]',
                    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(session_id) REFERENCES sessions(id)
                )
            """))
            db.execute(text("""
                CREATE INDEX IF NOT EXISTS idx_master_policies_session_id
                ON master_policies(session_id)
            """))
            db.execute(text("""
                CREATE INDEX IF NOT EXISTS idx_master_policies_id
                ON master_policies(master_policy_id)
            """))
            db.commit()
            logger.info("✓ Migration complete: master_policies table created")
        else:
            logger.debug("✓ master_policies table already exists")
            
    except Exception as e:
        logger.warning(f"⚠️  Migration check failed: {e}")
        db.rollback()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage app startup and shutdown."""
    logger.info("🔄 Initializing application...")
    
    # Startup phase
    try:
        logger.info("Initializing database...")
        init_db()
        logger.info("✓ Database tables created/verified")
        
        # Run pending migrations
        db = SessionLocal()
        try:
            _run_pending_migrations(db)
        finally:
            db.close()
        
        # Create demo user if it doesn't exist
        db = SessionLocal()
        try:
            demo_user = auth_crud.get_user_by_email(db, "demo@example.com")
            if not demo_user:
                logger.info("Creating demo user for testing...")
                auth_crud.create_user(
                    db=db,
                    email="demo@example.com",
                    username="demo",
                    password="Demo1234!",
                    full_name="Demo User",
                    role=UserRole.COMPLIANCE_OFFICER,
                    is_approved=True,   # demo account is pre-approved
                )
                logger.info("✓ Demo user created: demo@example.com / Demo1234!")
            else:
                logger.info("✓ Demo user already exists")

            # Seed admin user
            admin_user = auth_crud.get_user_by_email(db, "admin@complianceiq.com")
            if not admin_user:
                auth_crud.create_user(
                    db=db,
                    email="admin@complianceiq.com",
                    username="admin",
                    password="Admin1234!",
                    full_name="System Administrator",
                    role=UserRole.ADMIN,
                    is_approved=True,
                )
                logger.info("✓ Admin user created: admin@complianceiq.com / Admin1234!")
            else:
                logger.info("✓ Admin user already exists")
        finally:
            db.close()
        
        logger.info("📊 Available frameworks: %s", ", ".join(FRAMEWORKS.keys()))
        logger.info("✓ Server ready for requests")
    except Exception as e:
        logger.error(f"❌ Failed to initialize app: {e}", exc_info=True)
        raise
    
    yield
    
    # Shutdown phase
    logger.info("🛑 Application shutdown initiated")
    
    # Cancel all remaining tasks
    pending = asyncio.all_tasks()
    for task in pending:
        if not task.done():
            logger.debug(f"Cancelling pending task: {task.get_name()}")
            task.cancel()
    
    # Wait for tasks to complete cancellation (with timeout)
    if pending:
        try:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=5.0)
            logger.info("✓ All pending tasks cancelled")
        except asyncio.TimeoutError:
            logger.warning("⚠️  Timeout waiting for tasks to cancel")
        except Exception as e:
            logger.warning(f"⚠️  Error cancelling tasks: {e}")
    
    # Shutdown executor
    _graceful_shutdown()
    
    logger.info("="*80)
    logger.info("✓ Application shut down gracefully")
    logger.info("="*80)

app = FastAPI(
    title="Compliance Intelligence Platform",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Middleware for tracking active requests ──────────────────────────────────

@app.middleware("http")
async def track_requests_middleware(request, call_next):
    """Block new non-health requests while shutting down."""
    if _is_shutting_down and request.url.path not in ["/health", "/status"]:
        return Response(
            content='{"error": "Server is shutting down"}',
            status_code=503,
            media_type="application/json"
        )
    return await call_next(request)

# ─── Health Endpoints ─────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "Compliance Intelligence Platform API",
        "status": "running",
        "version": "2.0.0"
    }

@app.get("/health", tags=["Health"])
async def health():
    global _is_shutting_down
    return {
        "status": "healthy" if not _is_shutting_down else "shutting_down",
        "shutting_down": _is_shutting_down
    }

@app.post("/shutdown", tags=["Health"])
async def shutdown(current_user: User = Depends(require_admin)):
    """
    Gracefully shutdown the server. Admin only.
    Initiates shutdown sequence and returns immediately.
    """
    global _is_shutting_down
    logger.info(f"📡 Shutdown endpoint triggered by admin: {current_user.username}")
    
    if _is_shutting_down:
        return {
            "status": "already_shutting_down",
            "message": "Server is already shutting down"
        }
    
    _is_shutting_down = True
    
    return {
        "status": "shutdown_initiated",
        "message": "Server shutdown has been initiated. Stop the process to fully shut down.",
    }

@app.get("/status", response_model=SystemStatus, tags=["Health"])
async def status():
    """Get comprehensive system status including shutdown state."""
    logger.debug("Status check requested")
    rot_info = get_rotation_info()
    return SystemStatus(
        status="operational" if not _is_shutting_down else "shutting_down",
        mistral_keys=rot_info.get("mistral_keys_available", 0),
        mistral_models=rot_info.get("mistral_models", []),
        mistral_total_slots=rot_info.get("mistral_total_slots", 0),
        groq_keys=rot_info.get("groq_keys_available", 0),
        groq_models=rot_info.get("groq_models", []),
        groq_total_slots=rot_info.get("groq_total_slots", 0),
        tavily_available=bool(TAVILY_API_KEY),
        supported_frameworks=list(FRAMEWORKS.keys()),
        version="2.0.0",
    )

# ─── Authentication Endpoints ─────────────────────────────────────────────────

@app.post("/auth/signup", response_model=dict, tags=["Authentication"], status_code=201)
async def signup(
    user_data: UserCreate,
    db: DBSession = Depends(get_db),
    context: dict = Depends(get_request_context),
):
    """Register a new account. Newly created accounts require admin approval before login."""
    try:
        user = auth_crud.create_user(
            db=db,
            email=user_data.email,
            username=user_data.username,
            password=user_data.password,
            full_name=user_data.full_name,
            is_approved=False,   # always start unapproved
        )
        logger.info(f"✓ New user registered (pending approval): {user.username} ({user.email})")
        return {
            "id": user.id,
            "email": user.email,
            "username": user.username,
            "full_name": user.full_name,
            "status": "pending_approval",
            "message": "Account created. Please wait for admin approval before logging in.",
        }
    except ValueError as e:
        logger.warning(f"Signup failed: {str(e)}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Signup error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create account")


@app.post("/auth/login", response_model=TokenResponse, tags=["Authentication"])
async def login(
    credentials: UserLogin,
    db: DBSession = Depends(get_db),
    context: dict = Depends(get_request_context),
):
    """Authenticate user and return JWT tokens. Account must be approved by an admin first."""
    try:
        user = auth_crud.authenticate_user(db, credentials.email, credentials.password)
    except PermissionError as e:
        if str(e) == "pending_approval":
            raise HTTPException(
                status_code=403,
                detail="Your account is pending admin approval. You will be notified once access is granted.",
            )
        raise HTTPException(status_code=403, detail=str(e))

    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    # Create tokens (sub must be a string per JWT spec; include role for middleware)
    access_token = create_access_token(data={"sub": str(user.id), "role": user.role.value})
    refresh_token = create_refresh_token(data={"sub": str(user.id)})
    expires_delta = timedelta(minutes=30)
    expires_at = datetime.utcnow() + expires_delta

    session = auth_crud.create_user_session(
        db=db,
        user_id=user.id,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        ip_address=context.get("ip_address"),
        user_agent=context.get("user_agent"),
    )
    logger.info(f"✓ User logged in: {user.username} (Session {session.id})")

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=int(expires_delta.total_seconds()),
        user=UserResponse.model_validate(user),
    )


@app.post("/auth/refresh", response_model=TokenResponse, tags=["Authentication"])
async def refresh(
    refresh_request: dict,
    db: DBSession = Depends(get_db),
    context: dict = Depends(get_request_context),
):
    """
    Refresh access token using refresh token.
    
    Args:
        refresh_request: Dict with 'refresh_token' key
        db: Database session
        context: Request context
        
    Returns:
        New TokenResponse with fresh access_token
    """
    refresh_token = refresh_request.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=400, detail="refresh_token required")
    
    try:
        payload = decode_token(refresh_token)
        user_id_str = payload.get("sub")
        
        if not user_id_str or payload.get("type") != "refresh":
            raise HTTPException(
                status_code=401,
                detail="Invalid refresh token",
            )
        
        user_id = int(user_id_str)  # Convert string back to int
    except (ValueError, TypeError):
        logger.warning("Invalid user_id in refresh token")
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    except Exception as e:
        logger.warning(f"Invalid refresh token: {str(e)}")
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    
    # Get user and verify session
    user = auth_crud.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    
    session = auth_crud.get_session_by_refresh_token(db, refresh_token)
    if not session:
        raise HTTPException(status_code=401, detail="Session not found or expired")
    
    # Create new access token (sub must be a string; include role for middleware)
    new_access_token = create_access_token(data={"sub": str(user.id), "role": user.role.value})
    
    # Update session with new tokens
    session.access_token = new_access_token
    db.commit()
    
    expires_delta = timedelta(minutes=30)
    logger.info(f"✓ Token refreshed for user: {user.username}")
    
    return TokenResponse(
        access_token=new_access_token,
        refresh_token=refresh_token,  # Keep same refresh token
        token_type="bearer",
        expires_in=int(expires_delta.total_seconds()),
        user=UserResponse.model_validate(user),
    )


@app.post("/auth/logout", tags=["Authentication"])
async def logout(
    current_user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    """
    Logout current user (revoke current session).
    
    Args:
        current_user: Current authenticated user
        db: Database session
        
    Returns:
        Success message
    """
    # Revoke all user sessions
    auth_crud.revoke_user_sessions(db, current_user.id)
    logger.info(f"✓ User logged out: {current_user.username}")
    
    return {
        "message": "Logged out successfully",
        "status": "success",
    }


@app.get("/auth/me", response_model=UserResponse, tags=["Authentication"])
async def get_current_user_profile(
    current_user: User = Depends(get_current_user),
):
    """
    Get current authenticated user's profile.
    
    Args:
        current_user: Current authenticated user (from dependency)
        
    Returns:
        UserResponse with user details
    """
    logger.debug(f"Profile requested for user: {current_user.username}")
    return UserResponse.model_validate(current_user)


@app.post("/auth/change-password", tags=["Authentication"])
async def change_password(
    password_change: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    """Change password for current user."""
    if not verify_password(password_change.old_password, current_user.password_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    if password_change.new_password != password_change.confirm_password:
        raise HTTPException(status_code=400, detail="New passwords do not match")
    auth_crud.update_user_password(db, current_user.id, password_change.new_password)
    logger.info(f"✓ Password changed for user: {current_user.username}")
    return {"message": "Password changed successfully", "status": "success"}


# ─── Admin — User Approval Endpoints ─────────────────────────────────────────


@app.get("/admin/users/pending", tags=["Admin"])
async def list_pending_users(
    admin: User = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    """List all users awaiting admin approval."""
    users = auth_crud.get_pending_users(db)
    return {"pending_users": [UserResponse.model_validate(u) for u in users]}


@app.get("/admin/users", tags=["Admin"])
async def list_all_users(
    admin: User = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    """List all users in the system."""
    users = auth_crud.list_users(db)
    return {"users": [UserResponse.model_validate(u) for u in users]}


@app.post("/admin/users/{user_id}/approve", tags=["Admin"])
async def approve_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    """Approve a pending user account so they can log in."""
    try:
        user = auth_crud.approve_user(db, user_id)
        logger.info(f"✓ Admin {admin.username} approved user {user.username}")
        return {"message": f"User {user.username} approved", "user": UserResponse.model_validate(user)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/admin/users/{user_id}/reject", tags=["Admin"])
async def reject_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    """Reject and delete a pending user account."""
    try:
        auth_crud.reject_user(db, user_id)
        logger.info(f"✓ Admin {admin.username} rejected user {user_id}")
        return {"message": f"User {user_id} rejected and removed"}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.patch("/admin/users/{user_id}/role", tags=["Admin"])
async def update_user_role(
    user_id: int,
    body: dict,
    admin: User = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    """Update a user's role."""
    role_str = body.get("role")
    try:
        new_role = UserRole(role_str)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid role: {role_str}")
    user = auth_crud.update_user(db, user_id, role=new_role)
    logger.info(f"✓ Admin {admin.username} set role of {user.username} to {new_role}")
    return {"message": f"Role updated", "user": UserResponse.model_validate(user)}

# ─── Frameworks ───────────────────────────────────────────────────────────────

@app.get("/frameworks", tags=["Frameworks"])
async def list_frameworks():
    logger.info("📋 Frameworks list requested")
    frameworks = get_all_frameworks()
    # Add confidence scores to each framework
    for fw in frameworks:
        if "confidence" not in fw:
            fw["confidence"] = 85  # Default confidence
    return {"frameworks": frameworks}

@app.get("/frameworks/{framework_id}", tags=["Frameworks"])
async def get_framework(framework_id: str):
    if framework_id not in FRAMEWORKS:
        raise HTTPException(status_code=404, detail=f"Framework '{framework_id}' not found")
    return {"id": framework_id, **FRAMEWORKS[framework_id]}

# ─── Policy Types ─────────────────────────────────────────────────────────────

@app.get("/policy-types", tags=["Policy"])
async def list_policy_types():
    return {"policy_types": {k: v["title"] for k, v in POLICY_TYPE_DEFS.items()}}

@app.get("/procedure-types", tags=["Procedure"])
async def list_procedure_types():
    return {"procedure_types": {k: v["title"] for k, v in PROCEDURE_TYPE_DEFS.items()}}

# ─── Organization Profiling (Placeholder) ─────────────────────────────────────

@app.post("/profile", tags=["Organization"])
async def profile_org(
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Profile an organization using AI analysis.
    Requires Compliance Officer or Admin role.
    """
    description = body.get("description", "")
    website = body.get("website", "")
    country = body.get("country", "")
    org_name_input = body.get("name", "")  # user-supplied org name from wizard
    
    if not description:
        logger.warning("❌ Profile request missing organization description")
        raise HTTPException(status_code=400, detail="Organization description required")
    
    logger.info(f"🔍 Profiling organization: {description[:50]}...")
    
    try:
        # Call the org_profiler agent
        result = await asyncio.get_running_loop().run_in_executor(
            executor,
            profile_organization,
            description,
            website,
            country
        )
        logger.info(f"✓ Organization profiled successfully")
        logger.info(f"  - Type: {result.org_type}")
        logger.info(f"  - Industries: {', '.join(result.industries_detected)}")
        logger.info(f"  - Recommended frameworks: {len(result.recommended_frameworks)}")
        
        # Save to database — prefer user-supplied name, fall back to AI description
        org = crud.get_or_create_org(
            db=db,
            description=description,
            name=org_name_input or result.org_description,
            website=website,
            country=country,
            
            org_type=result.org_type,
        )
        session = crud.create_session(
            db=db,
            org_id=org.id,
            industries_detected=result.industries_detected,
            regions_detected=result.regions_detected,
            analysis_summary=result.analysis_summary,
            recommended_frameworks=[f.model_dump() for f in result.recommended_frameworks],
        )
        db.commit()
        logger.info(f"✓ Session saved with ID {session.id}")
        
        # Return with session_id
        response_dict = result.model_dump()
        response_dict["session_id"] = session.id
        return response_dict
    except Exception as e:
        logger.error(f"❌ Profiling failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Profiling failed: {str(e)}")

# ─── Policy Generation (Placeholder) ───────────────────────────────────────────

@app.post("/policies/generate", tags=["Policy"])
async def generate_policy(
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Generate compliance policies using AI agents.
    Requires Compliance Officer or Admin role.
    """
    framework = body.get("framework", "iso-27001")
    org_name = body.get("org_name", "Your Organization")
    org_description = body.get("org_description", "")
    policy_types = body.get("policy_types", ["data_protection", "incident_response", "access_control"])
    org_context = body.get("org_context", {})
    personalization_data = body.get("personalization_data", {})  # CISO, DPO, tools, etc.
    session_id_from_request = body.get("session_id")  # link back to profiling session

    if framework not in FRAMEWORKS:
        logger.warning(f"❌ Unknown framework requested: {framework}")
        raise HTTPException(status_code=400, detail=f"Unknown framework: {framework}")
    
    logger.info(f"📝 Generating {len(policy_types)} policies for {org_name}")
    logger.info(f"   Framework: {framework}")
    logger.info(f"   Policy types: {', '.join(policy_types)}")
    
    try:
        # Call the policy generator agent in thread pool
        result = await asyncio.get_running_loop().run_in_executor(
            executor,
            generate_policies,
            org_description,
            org_name,
            framework,
            policy_types,
            org_context
        )
        logger.info(f"✓ Generated {len(result.policies)} policies")
        logger.info(f"   {result.summary}")
        
        # Find or create org + session for storing policies
        org = crud.get_or_create_org(db=db, description=org_description, name=org_name)
        if not org.id:
            db.flush()
        
        # Use session_id from request if provided (links to profiling run),
        # otherwise find latest session for org or create a new one
        if session_id_from_request:
            session = crud.get_session(db, session_id_from_request)
            if not session:
                logger.warning(f"⚠ session_id {session_id_from_request} not found, falling back to latest")
                session = None

        if not session_id_from_request or not session:
            session = db.query(Session).filter(Session.org_id == org.id).order_by(desc(Session.created_at)).first()
        if not session:
            session = crud.create_session(
                db=db,
                org_id=org.id,
                industries_detected=[],
                regions_detected=[],
                analysis_summary="",
                recommended_frameworks=[],
                personalization_data=personalization_data,
            )
        else:
            # Update existing session with personalization data
            if personalization_data:
                session.personalization_data = personalization_data
        
        # Save policies
        crud.save_policies(db=db, session_id=session.id, policies_response=result.model_dump())
        db.commit()
        logger.info(f"✓ Saved {len(result.policies)} policies to session {session.id}")
        
        return result
    except Exception as e:
        logger.error(f"❌ Policy generation failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Policy generation failed: {str(e)}")

# ─── Procedure Generation (Placeholder) ────────────────────────────────────────

@app.post("/procedures/generate", tags=["Procedure"])
async def generate_procedure(
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Generate compliance procedures using AI agents.
    Requires Compliance Officer or Admin role.
    """
    framework = body.get("framework", "iso-27001")
    org_name = body.get("org_name", "Your Organization")
    org_description = body.get("org_description", "")
    procedure_types = body.get("procedure_types", ["incident_response", "data_breach", "access_review"])
    org_context = body.get("org_context", {})
    personalization_data = body.get("personalization_data", {})  # CISO, DPO, tools, etc.
    session_id_from_request = body.get("session_id")  # link back to profiling session

    if framework not in FRAMEWORKS:
        logger.warning(f"❌ Unknown framework requested: {framework}")
        raise HTTPException(status_code=400, detail=f"Unknown framework: {framework}")
    
    logger.info(f"📋 Generating {len(procedure_types)} procedures for {org_name}")
    logger.info(f"   Framework: {framework}")
    logger.info(f"   Procedure types: {', '.join(procedure_types)}")
    
    try:
        # Call the procedure generator agent in thread pool
        result = await asyncio.get_running_loop().run_in_executor(
            executor,
            generate_procedures,
            org_description,
            org_name,
            framework,
            procedure_types,
            org_context
        )
        logger.info(f"✓ Generated {len(result.procedures)} procedures")
        logger.info(f"   {result.summary}")

        # Save procedures to database — link to profiling session if provided
        org = crud.get_or_create_org(db=db, description=org_description, name=org_name)
        if not org.id:
            db.flush()

        session = None
        if session_id_from_request:
            session = crud.get_session(db, session_id_from_request)
            if not session:
                logger.warning(f"⚠ session_id {session_id_from_request} not found for procedures, falling back")

        if not session:
            session = db.query(Session).filter(Session.org_id == org.id).order_by(desc(Session.created_at)).first()
        if not session:
            session = crud.create_session(
                db=db,
                org_id=org.id,
                industries_detected=[],
                regions_detected=[],
                analysis_summary="",
                recommended_frameworks=[],
                personalization_data=personalization_data,
            )
        else:
            # Update existing session with personalization data
            if personalization_data:
                session.personalization_data = personalization_data

        crud.save_procedures(db=db, session_id=session.id, procedures_response=result.model_dump())
        db.commit()
        logger.info(f"✓ Saved {len(result.procedures)} procedures to session {session.id}")

        return result
    except Exception as e:
        logger.error(f"❌ Procedure generation failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Procedure generation failed: {str(e)}")

# ─── History Endpoints ────────────────────────────────────────────────────────

@app.get("/history/org/{org_name}", tags=["History"])
async def get_org_history(
    org_name: str,
    limit: int = 20,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """Return all sessions for a specific org name (case-insensitive match)."""
    try:
        from sqlalchemy import func
        orgs = db.query(Organization).filter(
            func.lower(Organization.name) == org_name.lower()
        ).all()
        if not orgs:
            # fallback: match by description
            orgs = db.query(Organization).filter(
                func.lower(Organization.description).contains(org_name.lower())
            ).all()
        if not orgs:
            return {"sessions": []}

        org_ids = [o.id for o in orgs]
        from db.models import Policy, Procedure
        from sqlalchemy import func

        policy_counts = (
            db.query(Policy.session_id, func.count(Policy.id).label("policy_count"))
            .group_by(Policy.session_id)
            .subquery()
        )
        procedure_counts = (
            db.query(Procedure.session_id, func.count(Procedure.id).label("procedure_count"))
            .group_by(Procedure.session_id)
            .subquery()
        )

        sessions = (
            db.query(Session)
            .outerjoin(policy_counts,    Session.id == policy_counts.c.session_id)
            .outerjoin(procedure_counts, Session.id == procedure_counts.c.session_id)
            .filter(Session.org_id.in_(org_ids))
            .filter(
                (func.coalesce(policy_counts.c.policy_count, 0) +
                 func.coalesce(procedure_counts.c.procedure_count, 0)) > 0
            )
            .order_by(desc(Session.created_at))
            .limit(limit)
            .all()
        )
        result = []
        for s in sessions:
            result.append({
                "session_id":   s.id,
                "org_id":       s.org_id,
                "org_name":     s.organization.name or s.organization.description,
                "org_description": s.organization.description,
                "org_country":  s.organization.country,
                "org_website":  s.organization.website,
                "industries":   s.industries_detected or [],
                "regions":      s.regions_detected or [],
                "summary":      s.analysis_summary,
                "selected_frameworks": s.selected_frameworks or [],
                "recommended_frameworks": s.recommended_frameworks or [],
                "policy_count":    len(s.policies),
                "procedure_count": len(s.procedures),
                "created_at":   s.created_at.isoformat() if s.created_at else "",
            })
        return {"sessions": result}
    except Exception as e:
        logger.error(f"❌ Org history retrieval failed: {str(e)}", exc_info=True)
        return {"sessions": []}


@app.get("/history", tags=["History"])
async def get_history(
    limit: int = 50,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """Return all past sessions with org & policy/procedure counts"""
    try:
        history = crud.get_full_history(db, limit=limit)
        logger.info(f"✓ Retrieved {len(history)} sessions from history")
        return {"sessions": history}
    except Exception as e:
        logger.error(f"❌ History retrieval failed: {str(e)}", exc_info=True)
        return {"sessions": []}

@app.get("/history/{session_id}", tags=["History"])
async def get_session_detail(
    session_id: int,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """Return full detail for one session with all policies and procedures"""
    try:
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        
        policies = crud.get_policies_for_session(db, session_id)
        procedures = crud.get_procedures_for_session(db, session_id)
        
        return {
            "session_id": session.id,
            "org_id": session.org_id,
            "org_name": session.organization.name or session.organization.description,
            "org_description": session.organization.description,
            "org_type": session.organization.org_type,
            "org_country": session.organization.country or None,
            "org_website": session.organization.website or None,
            "industries": session.industries_detected or [],
            "regions": session.regions_detected or [],
            "summary": session.analysis_summary,
            "selected_frameworks": session.selected_frameworks or [],
            "created_at": session.created_at.isoformat() if session.created_at else "",
            "policies": [
                {
                    "id": p.id,
                    "policy_id": p.policy_id,
                    "framework": p.framework,
                    "policy_type": p.policy_type,
                    "title": p.title,
                    "version": p.version,
                    "effective_date": p.effective_date,
                    "review_date": p.review_date,
                    "owner": p.owner,
                    "sections": p.sections,
                }
                for p in policies
            ],
            "procedures": [
                {
                    "id": p.id,
                    "procedure_id": p.procedure_id,
                    "framework": p.framework,
                    "procedure_type": p.procedure_type,
                    "title": p.title,
                    "purpose": p.purpose,
                    "scope": p.scope,
                    "frequency": p.frequency,
                    "owner": p.owner,
                    "steps": p.steps,
                }
                for p in procedures
            ],
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Session detail retrieval failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to retrieve session: {str(e)}")

@app.patch("/history/{session_id}/frameworks", tags=["History"])
async def update_session_frameworks(
    session_id: int,
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """Update frameworks for a session"""
    try:
        selected = body.get("selected_frameworks", [])
        crud.update_session_frameworks(db, session_id, selected)
        db.commit()
        logger.info(f"✓ Updated session {session_id} frameworks: {selected}")
        return {"session_id": session_id, "selected_frameworks": selected}
    except Exception as e:
        logger.error(f"❌ Framework update failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update frameworks: {str(e)}")

@app.post("/history/{session_id}/regenerate", tags=["History"])
async def regenerate_session(
    session_id: int,
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Regenerate policies and/or procedures for an existing session without
    re-entering org info. Accepts optional policy_types, procedure_types,
    and org_context overrides. Returns the new combined results.
    """
    session = crud.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    org = session.organization
    org_name        = org.name or org.description
    org_description = org.description
    org_context     = body.get("org_context", {})
    framework       = body.get("framework", "")
    policy_types    = body.get("policy_types", [])
    procedure_types = body.get("procedure_types", [])
    frameworks      = body.get("frameworks", session.selected_frameworks or [])

    if framework and framework not in frameworks:
        frameworks = [framework]

    if not frameworks:
        raise HTTPException(status_code=400, detail="No frameworks available for session")

    all_policies: list = []
    all_procedures: list = []

    for fw in frameworks:
        if fw not in FRAMEWORKS:
            continue
        if policy_types:
            try:
                pol = await asyncio.get_running_loop().run_in_executor(
                    executor, generate_policies,
                    org_description, org_name, fw, policy_types, org_context,
                )
                # Stamp IDs with a short timestamp to avoid collisions across runs
                ts = datetime.now().strftime("%m%d%H%M")
                for p in pol.policies:
                    p.policy_id = f"{p.policy_id}-{ts}"
                crud.save_policies(db=db, session_id=session_id, policies_response=pol.model_dump())
                all_policies.extend([p.model_dump() for p in pol.policies])
                logger.info(f"✓ Regenerated {len(pol.policies)} {fw} policies for session {session_id}")
            except Exception as e:
                logger.error(f"Regenerate policy failed for {fw}: {e}")

        if procedure_types:
            try:
                proc = await asyncio.get_running_loop().run_in_executor(
                    executor, generate_procedures,
                    org_description, org_name, fw, procedure_types, org_context,
                )
                ts = datetime.now().strftime("%m%d%H%M")
                for p in proc.procedures:
                    p.procedure_id = f"{p.procedure_id}-{ts}"
                crud.save_procedures(db=db, session_id=session_id, procedures_response=proc.model_dump())
                all_procedures.extend([p.model_dump() for p in proc.procedures])
                logger.info(f"✓ Regenerated {len(proc.procedures)} {fw} procedures for session {session_id}")
            except Exception as e:
                logger.error(f"Regenerate procedure failed for {fw}: {e}")

    db.commit()
    return {
        "session_id": session_id,
        "org_name": org_name,
        "frameworks": frameworks,
        "policies": all_policies,
        "procedures": all_procedures,
        "policy_count": len(all_policies),
        "procedure_count": len(all_procedures),
    }


@app.delete("/history/{session_id}", tags=["History"])
async def delete_session(
    session_id: int,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """Delete a session and all associated policies/procedures. Requires Compliance Officer or Admin."""
    try:
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        # Explicitly load child collections into the session identity map
        # so SQLAlchemy's cascade="all, delete-orphan" fires correctly.
        # This also ensures correct behaviour even if PRAGMA foreign_keys
        # hasn't propagated to the current connection.
        _ = session.policies
        _ = session.procedures

        db.delete(session)
        db.commit()
        logger.info(f"✓ Deleted session {session_id} (+ its policies and procedures)")
        return {"deleted": session_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Session deletion failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete session: {str(e)}")

# ─── Export Endpoints ─────────────────────────────────────────────────────────

@app.post("/export/docx", tags=["Export"])
async def export_docx(
    body: dict,
    current_user: User = Depends(require_read_access),
):
    """
    Generate a professional DOCX compliance document package.
    Accepts the same payload shape that StepResults holds in the wizard store:
      { org_name, frameworks, policies[], procedures[] }
    Returns a .docx file download.
    """
    org_name   = body.get("org_name", "Organization")
    frameworks = body.get("frameworks", [])
    policies   = body.get("policies", [])
    procedures = body.get("procedures", [])

    if not policies and not procedures:
        raise HTTPException(status_code=400, detail="No policies or procedures provided")

    try:
        docx_bytes = await asyncio.get_running_loop().run_in_executor(
            executor,
            build_compliance_docx,
            org_name,
            frameworks,
            policies,
            procedures,
        )
        safe_name = org_name.replace(" ", "_").replace("/", "-")[:40]
        filename  = f"{safe_name}_compliance.docx"
        logger.info(f"✓ DOCX export: {filename} ({len(docx_bytes):,} bytes)")
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        logger.error(f"❌ DOCX export failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


@app.get("/export/session/{session_id}/docx", tags=["Export"])
async def export_session_docx(
    session_id: int,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """
    Export a previously saved session (from history) as a DOCX file.
    """
    try:
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        policies   = crud.get_policies_for_session(db, session_id)
        procedures = crud.get_procedures_for_session(db, session_id)

        if not policies and not procedures:
            raise HTTPException(status_code=404, detail="No documents found for this session")

        org_name   = session.organization.name or session.organization.description
        frameworks = list({p.framework for p in policies} | {p.framework for p in procedures})

        pol_dicts  = [
            {
                "policy_id":    p.policy_id,
                "framework":    p.framework,
                "policy_type":  p.policy_type,
                "title":        p.title,
                "version":      p.version,
                "effective_date": p.effective_date or "",
                "review_date":  p.review_date or "",
                "applicable_to": p.applicable_to or "",
                "owner":        p.owner or "",
                "classification": p.classification or "Internal",
                "sections":     p.sections or [],
            }
            for p in policies
        ]
        proc_dicts = [
            {
                "procedure_id":  p.procedure_id,
                "framework":     p.framework,
                "procedure_type": p.procedure_type,
                "title":         p.title,
                "version":       "1.0",
                "purpose":       p.purpose or "",
                "scope":         p.scope or "",
                "frequency":     p.frequency or "",
                "owner":         p.owner or "",
                "escalation_path": p.escalation_path or "",
                "steps":         p.steps or [],
            }
            for p in procedures
        ]

        docx_bytes = await asyncio.get_running_loop().run_in_executor(
            executor,
            build_compliance_docx,
            org_name,
            frameworks,
            pol_dicts,
            proc_dicts,
        )
        safe_name = org_name.replace(" ", "_").replace("/", "-")[:40]
        filename  = f"{safe_name}_session_{session_id}.docx"
        logger.info(f"✓ Session DOCX export: {filename} ({len(docx_bytes):,} bytes)")
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Session DOCX export failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


# ─── Master Policy Consolidation ──────────────────────────────────────────────

@app.post("/policies/consolidate", tags=["Master Policy"])
async def consolidate_session_policies(
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Consolidate all policies from a session into a single unified master policy.
    This policy is aligned with all selected frameworks and organized by domain.
    
    Request body:
      {
        "session_id": 42,
        "regenerate": false  # if true, deletes existing master policy and recreates
      }
    """
    session_id = body.get("session_id")
    regenerate = body.get("regenerate", False)
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    try:
        # Get session
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        
        # Get policies for session
        policies = crud.get_policies_for_session(db, session_id)
        if not policies:
            raise HTTPException(status_code=400, detail="No policies found for this session")
        
        # If regenerate is true, delete existing master policy
        if regenerate:
            logger.info(f"🔄 Regenerating master policy for session {session_id}")
            crud.delete_master_policy_for_session(db, session_id)
            db.commit()
        else:
            # Check if master policy already exists
            existing = crud.get_master_policy_for_session(db, session_id)
            if existing:
                logger.info(f"✓ Master policy already exists for session {session_id}")
                return {
                    "master_policy_id": existing.master_policy_id,
                    "title": existing.title,
                    "message": "Master policy already consolidated. Set regenerate=true to recreate.",
                    "domains_count": len(existing.domains),
                    "frameworks": existing.aligned_frameworks,
                }
        
        logger.info(f"🔄 Consolidating {len(policies)} policies from session {session_id}")
        
        # Convert policies to dict format
        policies_dicts = [
            {
                "policy_id": p.policy_id,
                "framework": p.framework,
                "policy_type": p.policy_type,
                "title": p.title,
                "version": p.version,
                "sections": p.sections or [],
                "owner": p.owner,
            }
            for p in policies
        ]
        
        # Call consolidator in thread pool
        consolidated = await asyncio.get_running_loop().run_in_executor(
            executor,
            consolidate_policies,
            session.organization.name or session.organization.description,
            session.organization.description,
            session.selected_frameworks,
            policies_dicts,
            None,  # org_context
            session.personalization_data,
        )
        
        if not consolidated:
            raise HTTPException(status_code=500, detail="Policy consolidation failed")
        
        # Save master policy to database
        master = crud.save_master_policy(db, session_id, consolidated)
        db.commit()
        
        logger.info(f"✓ Master policy consolidated and saved: {master.master_policy_id}")
        
        return {
            "master_policy_id": master.master_policy_id,
            "title": master.title,
            "frameworks": master.aligned_frameworks,
            "domains_count": len(master.domains),
            "executive_summary": master.executive_summary,
            "created_at": master.created_at.isoformat() if master.created_at else None,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Policy consolidation failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Consolidation failed: {str(e)}")


@app.get("/policies/master/{session_id}", tags=["Master Policy"])
async def get_master_policy(
    session_id: int,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """
    Retrieve the consolidated master policy for a session.
    """
    try:
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        
        master = crud.get_master_policy_for_session(db, session_id)
        if not master:
            raise HTTPException(status_code=404, detail="No master policy found. Run consolidation first.")
        
        return {
            "master_policy_id": master.master_policy_id,
            "title": master.title,
            "version": master.version,
            "executive_summary": master.executive_summary,
            "aligned_frameworks": master.aligned_frameworks,
            "consolidation_notes": master.consolidation_notes,
            "domains": master.domains,
            "compliance_matrix": master.compliance_matrix,
            "implementation_roadmap": master.implementation_roadmap,
            "created_at": master.created_at.isoformat() if master.created_at else None,
            "updated_at": master.updated_at.isoformat() if master.updated_at else None,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Failed to retrieve master policy: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to retrieve master policy: {str(e)}")


@app.post("/export/master-policy/{session_id}/docx", tags=["Master Policy"])
async def export_master_policy_docx(
    session_id: int,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_read_access),
):
    """
    Export the consolidated master policy as a professional DOCX file.
    """
    try:
        session = crud.get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        
        master = crud.get_master_policy_for_session(db, session_id)
        if not master:
            raise HTTPException(status_code=404, detail="No master policy found. Run consolidation first.")
        
        # For master policy export, we create a specialized export
        # Convert master policy to document format
        org_name = session.organization.name or session.organization.description
        
        docx_bytes = await asyncio.get_running_loop().run_in_executor(
            executor,
            _build_master_policy_docx,
            org_name,
            master.aligned_frameworks,
            master.model_dump() if hasattr(master, 'model_dump') else {
                "master_policy_id": master.master_policy_id,
                "title": master.title,
                "version": master.version,
                "executive_summary": master.executive_summary,
                "aligned_frameworks": master.aligned_frameworks,
                "consolidation_notes": master.consolidation_notes,
                "domains": master.domains,
                "compliance_matrix": master.compliance_matrix,
                "implementation_roadmap": master.implementation_roadmap,
            },
        )
        
        safe_name = org_name.replace(" ", "_").replace("/", "-")[:40]
        filename = f"{safe_name}_master_policy.docx"
        logger.info(f"✓ Master policy DOCX export: {filename} ({len(docx_bytes):,} bytes)")
        
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Master policy export failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


def _build_master_policy_docx(org_name: str, frameworks: list, master_policy: dict) -> bytes:
    """Build a professional DOCX for the master policy."""
    from export.docx_builder import (
        _build_cover_page, _build_revision_history, _add_horizontal_rule,
        DARK_BLUE, MID_BLUE, LIGHT_BLUE, TABLE_FILL, WHITE, Pt, 
        WD_ALIGN_PARAGRAPH, WD_TABLE_ALIGNMENT, Document, _set_cell_bg, _cell_text,
    )
    
    doc = Document()
    
    # ─── Cover Page ────────────────────────────────────────────────────────────
    _build_cover_page(doc, org_name, frameworks, datetime.now().strftime("%d %B %Y"))
    
    # ─── Master Policy Title Page ────────────────────────────────────────────────
    title = doc.add_heading("Master Compliance Policy", level=1)
    title.runs[0].font.color.rgb = DARK_BLUE
    
    subtitle = doc.add_paragraph(master_policy.get("title", "Unified Compliance Policy"))
    subtitle_run = subtitle.runs[0]
    subtitle_run.font.size = Pt(14)
    subtitle_run.font.color.rgb = MID_BLUE
    
    doc.add_paragraph()  # spacing
    
    # Executive Summary
    if master_policy.get("executive_summary"):
        summary_heading = doc.add_heading("Executive Summary", level=2)
        summary_heading.runs[0].font.color.rgb = MID_BLUE
        summary_para = doc.add_paragraph(master_policy["executive_summary"])
        for run in summary_para.runs:
            run.font.size = Pt(10)
        doc.add_paragraph()
    
    # Frameworks
    frameworks_heading = doc.add_heading("Aligned Frameworks", level=2)
    frameworks_heading.runs[0].font.color.rgb = MID_BLUE
    frameworks_para = doc.add_paragraph(", ".join(master_policy.get("aligned_frameworks", [])))
    for run in frameworks_para.runs:
        run.font.size = Pt(11)
        run.bold = True
    
    doc.add_page_break()
    
    # ─── Domains and Requirements ───────────────────────────────────────────────
    for domain in master_policy.get("domains", []):
        domain_heading = doc.add_heading(domain.get("domain_name", "Domain"), level=2)
        domain_heading.runs[0].font.color.rgb = MID_BLUE
        
        # Domain description
        if domain.get("domain_description"):
            desc_para = doc.add_paragraph(domain["domain_description"])
            for run in desc_para.runs:
                run.font.size = Pt(10)
                run.italic = True
        
        # Integrated requirements
        for req in domain.get("integrated_requirements", []):
            req_heading = doc.add_heading(req.get("title", "Requirement"), level=3)
            req_heading.runs[0].font.color.rgb = RGBColor(0x44, 0x72, 0xC4)
            
            # Requirement details table
            req_table = doc.add_table(rows=5, cols=2)
            req_table.style = "Table Grid"
            
            details = [
                ("Requirement ID", req.get("requirement_id", "")),
                ("Frameworks", ", ".join(req.get("frameworks", []))),
                ("Framework References", "; ".join(req.get("framework_references", []))),
                ("Responsibility", req.get("responsibility", "")),
                ("Mandatory", "Yes" if req.get("is_mandatory") else "No"),
            ]
            
            for i, (label, value) in enumerate(details):
                _set_cell_bg(req_table.rows[i].cells[0], LIGHT_BLUE)
                _cell_text(req_table.rows[i].cells[0], label, bold=True, size=9, colour=DARK_BLUE)
                _cell_text(req_table.rows[i].cells[1], value, size=9)
            
            # Description
            if req.get("description"):
                desc_heading = doc.add_heading("Description", level=4)
                desc_heading.runs[0].font.color.rgb = RGBColor(0x70, 0x70, 0x70)
                desc_para = doc.add_paragraph(req["description"])
                for run in desc_para.runs:
                    run.font.size = Pt(10)
            
            # Implementation steps
            if req.get("implementation_steps"):
                steps_heading = doc.add_heading("Implementation Steps", level=4)
                steps_heading.runs[0].font.color.rgb = RGBColor(0x70, 0x70, 0x70)
                for step in req["implementation_steps"]:
                    step_para = doc.add_paragraph(step, style="List Number")
                    for run in step_para.runs:
                        run.font.size = Pt(10)
            
            doc.add_paragraph()  # spacing
    
    # ─── Compliance Matrix ──────────────────────────────────────────────────────
    if master_policy.get("compliance_matrix"):
        doc.add_page_break()
        matrix_heading = doc.add_heading("Compliance Control Matrix", level=1)
        matrix_heading.runs[0].font.color.rgb = DARK_BLUE
        
        matrix_data = master_policy["compliance_matrix"]
        if matrix_data:
            # Build matrix table
            headers = ["Control Name"] + list(set([k for row in matrix_data for k in row.keys() if k != "control_name"]))
            matrix_table = doc.add_table(rows=1 + len(matrix_data), cols=len(headers))
            matrix_table.style = "Table Grid"
            
            # Header row
            for i, header in enumerate(headers):
                _set_cell_bg(matrix_table.rows[0].cells[i], DARK_BLUE)
                _cell_text(matrix_table.rows[0].cells[i], header, bold=True, size=9, colour=WHITE, align=WD_ALIGN_PARAGRAPH.CENTER)
            
            # Data rows
            for row_idx, row_data in enumerate(matrix_data):
                for col_idx, header in enumerate(headers):
                    value = row_data.get(header, "") if header != "control_name" else row_data.get("control_name", "")
                    _cell_text(matrix_table.rows[row_idx + 1].cells[col_idx], value, size=9)
    
    # ─── Implementation Roadmap ─────────────────────────────────────────────────
    if master_policy.get("implementation_roadmap"):
        doc.add_page_break()
        roadmap_heading = doc.add_heading("Implementation Roadmap", level=1)
        roadmap_heading.runs[0].font.color.rgb = DARK_BLUE
        
        for phase in master_policy["implementation_roadmap"]:
            phase_heading = doc.add_heading(
                f"Phase {phase.get('phase')}: {phase.get('focus')}",
                level=2
            )
            phase_heading.runs[0].font.color.rgb = MID_BLUE
            
            doc.add_paragraph(f"Duration: {phase.get('duration')}")
            
            if phase.get("controls"):
                controls_heading = doc.add_heading("Key Controls", level=3)
                for control in phase["controls"]:
                    doc.add_paragraph(control, style="List Bullet")
    
    # Convert to bytes
    docx_buffer = io.BytesIO()
    doc.save(docx_buffer)
    return docx_buffer.getvalue()


# ─── Personalization Questions ────────────────────────────────────────────────

POLICY_TYPES_MAP = {
    "data_protection": "Data Protection & Privacy",
    "incident_response": "Incident Response",
    "access_control": "Access Control & IAM",
    "data_retention": "Data Retention & Disposal",
    "third_party_risk": "Third-Party Risk Management",
    "acceptable_use": "Acceptable Use",
    "business_continuity": "Business Continuity & DR",
    "encryption": "Encryption & Key Management",
}
PROCEDURE_TYPES_MAP = {
    "incident_response": "Security Incident Response",
    "data_breach": "Data Breach Notification",
    "access_review": "Periodic Access Review",
    "vendor_assessment": "Vendor Due Diligence",
    "data_subject_request": "Data Subject Rights Request",
    "risk_assessment": "Risk Assessment",
    "backup_recovery": "Backup & Recovery Testing",
    "security_awareness": "Security Awareness Training",
    "change_management": "Change Management",
    "vulnerability_management": "Vulnerability Management",
}

def _static_questions(frameworks: list) -> list:
    base = [
        {"key": "ciso_contact",         "label": "CISO / Security Officer — name and email",        "hint": "e.g. Jane Smith, ciso@acme.com",          "type": "text",  "category": "contacts"},
        {"key": "dpo_contact",          "label": "Data Protection Officer — name and email",          "hint": "e.g. John Doe, dpo@acme.com",             "type": "text",  "category": "contacts"},
        {"key": "incident_email",       "label": "Security incident reporting email / alias",         "hint": "e.g. security@acme.com",                  "type": "email", "category": "contacts"},
        {"key": "legal_contact",        "label": "Legal / Compliance counsel contact",               "hint": "e.g. General Counsel or external firm",   "type": "text",  "category": "contacts"},
        {"key": "siem_tool",            "label": "SIEM / log monitoring tool used",                  "hint": "e.g. Splunk, Microsoft Sentinel, Datadog", "type": "text",  "category": "tools"},
        {"key": "ticketing_tool",       "label": "Incident & task ticketing system",                 "hint": "e.g. JIRA, ServiceNow, Freshdesk",        "type": "text",  "category": "tools"},
        {"key": "iam_tool",             "label": "Identity & Access Management (IAM) tool",          "hint": "e.g. Okta, Azure AD, Google Workspace",   "type": "text",  "category": "tools"},
        {"key": "backup_tool",          "label": "Backup & recovery tool",                           "hint": "e.g. Veeam, AWS Backup, Acronis",         "type": "text",  "category": "tools"},
        {"key": "data_classification",  "label": "Data classification levels your org uses",         "hint": "e.g. Public, Internal, Confidential",     "type": "text",  "category": "processes"},
        {"key": "retention_period",     "label": "Standard data retention period",                   "hint": "e.g. 3 years customer data, 7 years financial", "type": "text", "category": "processes"},
        {"key": "incident_response_sla","label": "Incident response SLA / notification window",      "hint": "e.g. 72 hours (GDPR), 60 days (HIPAA)",   "type": "text",  "category": "processes"},
        {"key": "employee_count",       "label": "Approximate employee count",                       "hint": "e.g. 50, 200–500, 1000+",                 "type": "text",  "category": "technical"},
    ]
    if "GDPR" in frameworks:
        base.insert(2, {"key": "dpa_registration", "label": "ICO / DPA registration number (if applicable)", "hint": "e.g. ZA123456 (UK ICO)", "type": "text", "category": "legal"})
    if "HIPAA" in frameworks:
        base.insert(2, {"key": "covered_entity_type", "label": "HIPAA covered entity type", "hint": "", "type": "select",
                        "options": ["Healthcare Provider", "Health Plan", "Health Clearinghouse", "Business Associate"], "category": "legal"})
    if "PCI-DSS" in frameworks:
        base.insert(2, {"key": "merchant_level", "label": "PCI-DSS merchant / service provider level", "hint": "e.g. Level 1 (>6M transactions/yr)", "type": "select",
                        "options": ["Level 1", "Level 2", "Level 3", "Level 4", "Service Provider Level 1", "Service Provider Level 2"], "category": "legal"})
    return base


@app.post("/personalization/generate-questions", tags=["Personalization"])
async def generate_personalization_questions(
    body: dict,
    current_user: User = Depends(require_write_access),
):
    """
    Generate AI-tailored personalization questions based on org profile,
    selected frameworks, and chosen policy/procedure types.
    Falls back to a curated static list if the LLM call fails.
    """
    import json as _json
    import re as _re

    org_name        = body.get("org_name", "")
    org_description = body.get("org_description", "")
    org_country     = body.get("org_country", "")
    frameworks      = body.get("frameworks", [])
    policy_types    = body.get("policy_types", [])
    procedure_types = body.get("procedure_types", [])

    policy_names  = [POLICY_TYPES_MAP.get(p, p) for p in policy_types]
    proc_names    = [PROCEDURE_TYPES_MAP.get(p, p) for p in procedure_types]

    system_prompt = (
        "You are a compliance documentation specialist. Generate a SHORT, focused list of personalization questions "
        "to collect specific details needed to make compliance documents completely tailored — replacing generic placeholders.\n\n"
        "Return ONLY a valid JSON array. No explanation, no markdown.\n\n"
        "Each object must have: key (snake_case), label, hint, type (text/email/phone/textarea/select), "
        "category (contacts/tools/roles/processes/legal/technical), and optionally options (array, only for select).\n\n"
        "Rules: 8–14 questions total. Combine related topics. Ask about key contacts, internal tools (SIEM/ticketing/IAM/backup), "
        "registration numbers, timelines, data classification, retention. "
        "Tailor to the specific frameworks and doc types selected. Skip obvious things already collected."
    )
    user_prompt = (
        f"Organization: {org_name}\nDescription: {org_description}\nCountry: {org_country}\n"
        f"Frameworks: {', '.join(frameworks)}\nPolicies: {', '.join(policy_names)}\nProcedures: {', '.join(proc_names)}\n\n"
        "Return ONLY the JSON array."
    )

    try:
        llm = get_llm_with_fallback(temperature=0.3)
        full_prompt = f"{system_prompt}\n\n{user_prompt}"
        raw = llm.call([{"role": "user", "content": full_prompt}])
        if hasattr(raw, "content"):
            raw = raw.content
        raw = str(raw).strip()
        raw = _re.sub(r"^```json\s*", "", raw)
        raw = _re.sub(r"^```\s*", "", raw)
        raw = _re.sub(r"\s*```$", "", raw)
        questions = _json.loads(raw)
        if isinstance(questions, list) and questions:
            logger.info(f"AI generated {len(questions)} personalization questions")
            return {"questions": questions, "source": "ai"}
    except Exception as e:
        logger.warning(f"AI question generation failed, using static fallback: {e}")

    return {"questions": _static_questions(frameworks), "source": "static"}


# ─── Conversational Personalization ───────────────────────────────────────────

def _get_required_info_keys(frameworks: list, policy_types: list, procedure_types: list) -> dict:
    """
    Map frameworks and policy types to expected information keys.
    Returns dict of key -> { description, prompt, priority }
    """
    all_keys = {
        "ciso_contact": {
            "description": "CISO or Security Officer contact",
            "prompt": "Could you tell us about your CISO or Security Officer (name and email)?",
            "priority": "high",
            "categories": ["contacts"],
        },
        "dpo_contact": {
            "description": "Data Protection Officer contact",
            "prompt": "What's your DPO contact information?",
            "priority": "high" if "GDPR" in frameworks else "medium",
            "categories": ["contacts", "legal"],
        },
        "incident_email": {
            "description": "Security incident reporting email",
            "prompt": "What email or channel do you use for reporting security incidents?",
            "priority": "high",
            "categories": ["contacts"],
        },
        "siem_tool": {
            "description": "SIEM/log monitoring tool",
            "prompt": "What SIEM or log monitoring tool do you use?",
            "priority": "high",
            "categories": ["tools"],
        },
        "ticketing_tool": {
            "description": "Incident ticketing system",
            "prompt": "What ticketing system do you use for incidents?",
            "priority": "medium",
            "categories": ["tools"],
        },
        "iam_tool": {
            "description": "Identity & Access Management tool",
            "prompt": "What IAM tool do you use for access management?",
            "priority": "high",
            "categories": ["tools"],
        },
        "data_classification": {
            "description": "Data classification levels",
            "prompt": "How do you classify your data (e.g., Public, Internal, Confidential)?",
            "priority": "high",
            "categories": ["processes"],
        },
        "retention_period": {
            "description": "Data retention policy",
            "prompt": "What's your standard data retention period?",
            "priority": "high" if "GDPR" in frameworks else "medium",
            "categories": ["processes", "legal"],
        },
        "incident_response_sla": {
            "description": "Incident response SLA",
            "prompt": "What's your incident response SLA or notification window?",
            "priority": "high",
            "categories": ["processes"],
        },
        "employee_count": {
            "description": "Employee count",
            "prompt": "How many employees does your organization have?",
            "priority": "medium",
            "categories": ["technical"],
        },
    }
    
    # Filter based on frameworks
    if "GDPR" in frameworks:
        all_keys["dpa_registration"] = {
            "description": "DPA/ICO registration number",
            "prompt": "Do you have a DPA or ICO registration number?",
            "priority": "medium",
            "categories": ["legal"],
        }
    
    if "HIPAA" in frameworks:
        all_keys["covered_entity_type"] = {
            "description": "HIPAA entity type",
            "prompt": "What type of entity are you under HIPAA?",
            "priority": "high",
            "categories": ["legal"],
        }
    
    if "PCI-DSS" in frameworks:
        all_keys["merchant_level"] = {
            "description": "PCI-DSS merchant level",
            "prompt": "What's your PCI-DSS merchant or service provider level?",
            "priority": "high",
            "categories": ["legal"],
        }
    
    return all_keys


def _extract_info_from_text(text: str, required_keys: dict) -> List[dict]:
    """
    Extract key-value pairs from user text using simple pattern matching.
    Returns list of { key, value, confidence }.
    """
    import re
    extracted = []
    text_lower = text.lower()
    text_orig = text  # Keep original for email extraction
    
    # Simple extraction patterns - these are the primary matchers
    patterns = {
        "ciso_contact": [
            r"(?:ciso|chief\s+information\s+security\s+officer|security\s+officer|ciso\s+contact).*?[:\-]?\s*([^,\n]+(?:,\s*[\w\-\.]+@[\w\-\.][\w\-\.]*)?)",
            r"^(?!.*[a-z]{5})(.+?(?:,\s*[\w\-\.]+@[\w\-\.][\w\-\.]*)?)\s*(?:ciso|chief|security)",  # Loose matching for short lines
        ],
        "dpo_contact": r"(?:dpo|data\s+protection\s+officer).*?[:\-]?\s*([^,\n]+(?:,\s*[\w\-\.]+@[\w\-\.][\w\-\.]*)?)",
        "incident_email": r"(?:incident|security|report|breach).*?(?:email|contact|to).*?([\w\-\.]+@[\w\-\.][\w\-\.]*)|(?:report.*?(?:to|at)\s*)([\w\-\.]+@[\w\-\.][\w\-\.]*)",
        "legal_contact": r"(?:legal|counsel|compliance).*?(?:contact|officer).*?[:\-]?\s*([^,\n]+(?:,\s*[\w\-\.]+@[\w\-\.][\w\-\.]*)?)",
        "siem_tool": r"(?:siem|log|monitoring).*?(?:use|is|running|have).*?(\w+(?:\s+\w+)?)",
        "iam_tool": r"(?:iam|identity|okta|azure|google).*?(?:use|is|running|have).*?(\w+(?:\s+\w+)?)",
        "ticketing_tool": r"(?:ticket|jira|servicenow|fresh|linear|github).*?(?:use|is|running|have).*?(\w+(?:\s+\w+)?)",
        "backup_tool": r"(?:backup|recovery|veeam|acronis|commvault).*?(?:use|is|running|have).*?(\w+(?:\s+\w+)?)",
        "employee_count": r"(?:employee|staff|team|headcount).*?(?:is|has|around|about|approx|count)?.*?(\d+(?:\s*[-–]\s*\d+)?(?:\+)?)",
        # More flexible patterns for data_classification - try multiple approaches
        "data_classification": [
            r"(?:classify|classification|levels?).*?(?:is|are|use).*?([\w\s,]+?)(?:\.|,|$)",  # Formal way
            r"(?:data\s+classification|classification\s+levels?).*?[:\-]?\s*([\w\s,]+?)(?:\.|,|$)",  # With colon
            r"^(?:public|internal|confidential|restricted)[\w\s,]*$",  # Just the levels themselves
        ],
        "retention_period": [
            r"(?:retention|retain|keep|store).*?(?:for|period)?.*?(\d+\s+years?|[\w\s,]+?)(?:\.|,|$)",
            r"(?:financial|customer|employee).*?(?:data)?.*?[:\-]?\s*(\d+\s+years?)",  # Specific data types
        ],
        "incident_response_sla": r"(?:incident|response|sla|notification|timeline).*?(?:within|in|is).*?(\d+\s+hours?|days?|[\w\s]+?)(?:\.|,|$)",
    }
    
    for key, pattern in patterns.items():
        # Handle list of patterns for same key
        patterns_to_try = pattern if isinstance(pattern, list) else [pattern]
        
        for pat in patterns_to_try:
            match = re.search(pat, text_lower, re.IGNORECASE | re.DOTALL)
            if match:
                # Get the first captured group that isn't None
                value = None
                for i in range(1, (match.lastindex or 0) + 1):
                    if match.group(i):
                        value = match.group(i).strip()
                        break
                
                if value and len(value) > 2:  # Ensure we have meaningful content
                    extracted.append({
                        "key": key,
                        "value": value,
                        "confidence": 0.75,
                    })
                    break  # Stop after first successful match for this key
    
    return extracted


def _get_missing_info(required_keys: dict, extracted_so_far: dict, priority_threshold: str = "high") -> List[dict]:
    """
    Identify what information is still missing.
    Returns list of { key, description, prompt, priority }.
    """
    missing = []
    
    for key, metadata in required_keys.items():
        if key not in extracted_so_far and metadata["priority"] == priority_threshold:
            missing.append({
                "key": key,
                "description": metadata["description"],
                "prompt": metadata["prompt"],
                "priority": metadata["priority"],
            })
    
    return missing


def _extract_info_with_llm(user_message: str, missing_fields: List[dict], llm) -> List[dict]:
    """
    Use LLM to extract information from user message for fields that regex missed.
    This is a fallback for complex extraction scenarios.
    """
    import json as _json
    
    if not missing_fields:
        return []
    
    field_descriptions = "\n".join([f"- {f['key']}: {f['description']}" for f in missing_fields])
    
    system_prompt = (
        "You are a data extraction assistant. Extract structured information from user messages.\n"
        "Return ONLY valid JSON with extracted key-value pairs. Return empty object {} if nothing found.\n"
        "Example: {\"data_classification\": \"Public, Internal, Confidential\", \"employee_count\": \"50\"}"
    )
    
    user_prompt = (
        f"Extract any of these fields from the user message:\n{field_descriptions}\n\n"
        f"User message: {user_message}\n\n"
        f"Return ONLY JSON with the fields you can extract."
    )
    
    try:
        response = llm.call([{"role": "user", "content": f"{system_prompt}\n\n{user_prompt}"}])
        if hasattr(response, "content"):
            response = response.content
        response_text = str(response).strip()
        
        # Clean up JSON
        import re as _re
        response_text = _re.sub(r"^```json\s*", "", response_text)
        response_text = _re.sub(r"^```\s*", "", response_text)
        response_text = _re.sub(r"\s*```$", "", response_text)
        
        extracted_dict = _json.loads(response_text)
        
        # Convert to our format
        result = []
        for key, value in extracted_dict.items():
            if value and isinstance(value, str) and len(value.strip()) > 0:
                result.append({
                    "key": key,
                    "value": value.strip(),
                    "confidence": 0.6,  # Lower confidence for LLM extraction
                })
        
        return result
    except Exception as e:
        logger.debug(f"LLM extraction failed: {e}")
        return []


def _generate_suggestions(
    user_message: str,
    frameworks: list,
    extracted_so_far: dict,
    llm,
) -> List[str]:
    """
    Generate context-aware suggestions for next input.
    """
    import json as _json
    
    system_prompt = (
        "You are a compliance assistant helping collect organization details for compliance documentation.\n"
        "Based on what the user just said, generate 3-4 short, helpful suggestions for what they could mention next.\n"
        "Return ONLY a JSON array of strings, no explanation.\n"
        "Suggestions should be natural continuations or related topics.\n"
        "Example: ['We use Splunk for SIEM', 'Our incident response email is security@company.com']"
    )
    
    already_mentioned = ", ".join([f"{k}: {v}" for k, v in extracted_so_far.items()])
    user_prompt = (
        f"User just said: {user_message}\n\n"
        f"Frameworks: {', '.join(frameworks)}\n"
        f"Already mentioned: {already_mentioned}\n\n"
        f"Generate 3-4 natural suggestion options for what they could say next."
    )
    
    try:
        full_prompt = f"{system_prompt}\n\n{user_prompt}"
        raw = llm.call([{"role": "user", "content": full_prompt}])
        if hasattr(raw, "content"):
            raw = raw.content
        raw = str(raw).strip()
        # Clean up JSON
        import re as _re
        raw = _re.sub(r"^```json\s*", "", raw)
        raw = _re.sub(r"^```\s*", "", raw)
        raw = _re.sub(r"\s*```$", "", raw)
        suggestions = _json.loads(raw)
        return suggestions if isinstance(suggestions, list) else []
    except Exception as e:
        logger.warning(f"Failed to generate suggestions: {e}")
        return []


@app.post("/personalization/chat", tags=["Personalization"])
async def personalization_chat(
    request: PersonalizationChatRequest,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Conversational personalization endpoint.
    User provides free-form information, system extracts data and prompts for missing info.
    """
    frameworks = request.frameworks
    extracted_so_far = request.extracted_info.copy()
    
    # Get required information keys for these frameworks
    required_keys = _get_required_info_keys(frameworks, request.policy_types, request.procedure_types)
    
    # Extract information from user message
    llm = get_llm_with_fallback(temperature=0.3)
    newly_extracted = _extract_info_from_text(request.user_message, required_keys)
    
    # If extraction was minimal, try LLM-based extraction for missing high-priority fields
    current_missing = _get_missing_info(required_keys, {**extracted_so_far, **{item["key"]: item["value"] for item in newly_extracted}}, priority_threshold="high")
    
    if newly_extracted and current_missing:  # Only use LLM if we already extracted something and still have gaps
        try:
            llm_extraction = _extract_info_with_llm(request.user_message, current_missing, llm)
            newly_extracted.extend(llm_extraction)
        except:
            pass  # Fall back to regex-only extraction if LLM fails
    
    # Update accumulated info
    for item in newly_extracted:
        extracted_so_far[item["key"]] = item["value"]
    
    # Build conversation history
    conversation = request.conversation_history.copy()
    conversation.append({"role": "user", "content": request.user_message})
    
    # Check for missing high-priority info
    missing_high = _get_missing_info(required_keys, extracted_so_far, priority_threshold="high")
    
    # Generate suggestions for next input
    suggestions = _generate_suggestions(request.user_message, frameworks, extracted_so_far, llm)
    
    # Generate assistant response
    is_complete = len(missing_high) == 0
    
    if is_complete:
        assistant_msg = (
            "Great! I have all the key information I need. Your compliance documents are ready to be generated. "
            "Feel free to add any additional details or skip to generation."
        )
    elif missing_high:
        next_prompt = missing_high[0]["prompt"]
        assistant_msg = f"Thanks for that information! {next_prompt}"
    else:
        assistant_msg = "Got it. Anything else you'd like to add?"
    
    conversation.append({"role": "assistant", "content": assistant_msg})
    
    return PersonalizationChatResponse(
        extracted_info=newly_extracted,
        accumulated_info=extracted_so_far,
        suggestions=suggestions,
        missing_info=missing_high,
        assistant_message=assistant_msg,
        conversation_history=conversation,
        is_complete=is_complete,
    )


@app.get("/personalization/suggestions/{framework}", tags=["Personalization"])
async def get_personalization_suggestions(
    framework: str,
    query: Optional[str] = None,
    current_user: User = Depends(require_write_access),
):
    """
    Get framework-specific suggestions for personalization.
    Optional query parameter to filter suggestions.
    """
    suggestion_map = {
        "GDPR": [
            "We store data in EU data centers",
            "We have a Data Protection Officer (DPO)",
            "Our retention period is 3 years",
            "We use Okta for identity management",
            "Incident response SLA is 72 hours",
            "We classify data as: Public, Internal, Confidential",
            "CISO contact: security@company.com",
            "We use Splunk for SIEM",
        ],
        "HIPAA": [
            "We are a Healthcare Provider",
            "We encrypt data at rest and in transit",
            "Our backup is tested monthly",
            "Breach notification within 60 days",
            "BAA agreements in place with all vendors",
            "We use Microsoft 365 (HIPAA compliant)",
            "Incident response team established",
        ],
        "PCI-DSS": [
            "We are a Level 1 Merchant",
            "We use tokenization for payment data",
            "PCI scanning performed quarterly",
            "We use Fortanix for key management",
            "Network segmentation in place",
            "Multi-factor authentication enabled",
            "Card data not stored locally",
        ],
        "SOC 2": [
            "Type II audit completed annually",
            "Security monitoring 24/7",
            "Change management process in place",
            "Incident response plan documented",
            "Access controls reviewed quarterly",
            "Data backup tested monthly",
        ],
    }
    
    suggestions = suggestion_map.get(framework, [])
    
    # Filter by query if provided
    if query:
        query_lower = query.lower()
        suggestions = [s for s in suggestions if query_lower in s.lower()]
    
    return {"framework": framework, "suggestions": suggestions}


# ─── Combined Compliance Suite ────────────────────────────────────────────────

@app.post("/generate-compliance-suite", tags=["Combined"])
async def generate_compliance_suite(
    body: dict,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(require_write_access),
):
    """
    Generate policies + procedures for a given org and framework in one call.
    Accepts include_policies / include_procedures booleans to skip either.
    """
    org_description   = body.get("org_description", "")
    org_name          = body.get("org_name", "Your Organization")
    framework         = body.get("framework", "")
    include_policies  = body.get("include_policies",  True)
    include_procedures = body.get("include_procedures", True)
    policy_types      = body.get("policy_types",   ["data_protection", "incident_response", "access_control"])
    procedure_types   = body.get("procedure_types", ["incident_response", "data_breach", "access_review"])
    org_context       = body.get("org_context", {})

    if framework not in FRAMEWORKS:
        raise HTTPException(status_code=400, detail=f"Unknown framework: {framework}")

    result: dict = {"org_name": org_name, "framework": framework}

    if include_policies:
        try:
            pol = await asyncio.get_running_loop().run_in_executor(
                executor, generate_policies,
                org_description, org_name, framework, policy_types, org_context,
            )
            result["policies"] = pol.model_dump()
            logger.info(f"✓ Suite: {len(pol.policies)} policies for {framework}")
        except Exception as e:
            logger.error(f"Suite policy generation failed: {e}")
            result["policies_error"] = str(e)

    if include_procedures:
        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                executor, generate_procedures,
                org_description, org_name, framework, procedure_types, org_context,
            )
            result["procedures"] = proc.model_dump()
            logger.info(f"✓ Suite: {len(proc.procedures)} procedures for {framework}")
        except Exception as e:
            logger.error(f"Suite procedure generation failed: {e}")
            result["procedures_error"] = str(e)

    return result


# ─── Entry Point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    logger.info("")
    logger.info("🚀 Starting FastAPI server...")
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "8001"))
    logger.info(f"📍 API docs: http://localhost:{port}/docs (or replace localhost with your server IP)")
    logger.info(f"📊 Health check: http://localhost:{port}/health")
    logger.info("")
    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=True,
        log_level="info",
        access_log=True
    )
