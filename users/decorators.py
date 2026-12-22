from django.shortcuts import redirect
from functools import wraps

TOOLS_JOBS = ('Manager', 'Admin', 'Programmer', 'CEO')


def has_job(user, required_positions):
    profile = getattr(user, 'profile', None) if user.is_authenticated else None
    job = getattr(profile, 'job_position', None)
    return job is not None and job.name in required_positions


def job_required(required_positions):
    """
    Decorator to check if a user has one of the required job positions.
    Usage: @job_required(['Manager', 'Supervisor'])
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if has_job(request.user, required_positions):
                return view_func(request, *args, **kwargs)
            return redirect('no_access')  # Redirect if unauthorized
        return _wrapped_view
    return decorator
