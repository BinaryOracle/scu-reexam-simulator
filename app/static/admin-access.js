/** Explicit backend module grants; learner feature flags remain independent. */
export const ADMIN_VIEW_PERMISSIONS = Object.freeze({
  trainingAdmin: "training",
  codingAdmin: "coding",
  questionBank: "interview_bank",
  live: "courses",
  interview: "interviews",
  contest: "contests",
  announcementsAdmin: "announcements",
  homeLayoutAdmin: "home_layout",
  trends: "trends",
  users: "users",
  servicePackages: "packages",
  vouchers: "credits",
  systemSettings: "system_settings",
});
export function hasAdminPermission(user, permission) {
  return Boolean(
    user?.is_admin &&
      (user.is_superadmin || user.admin_permissions?.includes(permission)),
  );
}
export function adminAllowedViews(user) {
  const allowed = Object.keys(ADMIN_VIEW_PERMISSIONS).filter((view) =>
    hasAdminPermission(user, ADMIN_VIEW_PERMISSIONS[view]),
  );
  if (user?.is_admin && user.is_superadmin) {
    allowed.splice(allowed.indexOf("users") + 1, 0, "administrators");
    allowed.splice(allowed.indexOf("systemSettings"), 0, "operationLogs");
  }
  return [...(allowed.length ? allowed : ["adminDenied"]), "profile"];
}
export const FRONTEND_VIEW_ORDER = [
  "home",
  "trends",
  "live",
  "training",
  "coding",
  "interview",
  "contest",
  "packageStore",
  "referrals",
];

/** Identify removed management grants without changing learner feature flags. */
export function revokedAdminPermissions(previousUser, user) {
  return Object.values(ADMIN_VIEW_PERMISSIONS).filter(
    (permission) =>
      hasAdminPermission(previousUser, permission) &&
      !hasAdminPermission(user, permission),
  );
}
