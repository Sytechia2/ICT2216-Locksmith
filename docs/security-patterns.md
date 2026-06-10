# Security Patterns

## Object-Level Authorization for Customer-Owned Records

Use a generic 404 for customer-owned objects when the current user is not the owner. Do not return 403 for an existing object owned by another customer, because that confirms the ID exists.

Pattern:

1. Require login before accessing the route.
2. Validate the UUID format and return 404 for malformed IDs.
3. Query by both object ID and owner ID in the same database lookup.
4. Return 404 when the combined lookup finds no row.

Example:

```python
order = db.session.scalar(
    select(Order).where(
        Order.id == order_id,
        Order.customer_id == current_user.id,
    )
)
if order is None:
    abort(404)
```

Copy this pattern for bookings, reviews, support tickets, and any other customer-owned record.

## Technician-Owned Schedule and Availability

Technician schedule and availability routes must use the authenticated technician from the session, not a caller-supplied technician ID. If a route accepts a technician or user ID for filtering, compare it with the current user's ID and return a generic 404 when it does not match.

The `/jobs/schedule` route queries jobs by `Job.technician_id == current_user.id`. The `/profile/availability` route edits only the current technician's `User.availability_preferences`.
