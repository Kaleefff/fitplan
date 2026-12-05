// M1: the application user of the backend and the scheduler: readWrite on the fitplan
// database only, stored in admin (authSource stays admin). The root user
// (MONGO_INITDB_ROOT_USERNAME) is for tools and tests (docs/instructions/setup.md
// "Database roles").
//
// The mongo image runs it once, on an empty volume; scripts/db_app_roles.sh runs it in the
// running container for an existing volume. Safe to run again: an existing user gets the
// password and roles from the environment again. The password is never printed.
const user = process.env.MONGO_APP_USER;
const pwd = process.env.MONGO_APP_PASSWORD;
if (!user || !pwd) {
  throw new Error("02_app_user: MONGO_APP_USER and MONGO_APP_PASSWORD must be set (.env.example)");
}
if (user === process.env.MONGO_INITDB_ROOT_USERNAME) {
  throw new Error("02_app_user: MONGO_APP_USER must differ from the root user MONGO_USER");
}

const admin = db.getSiblingDB("admin");
const roles = [{ role: "readWrite", db: "fitplan" }];
if (admin.getUser(user)) {
  admin.updateUser(user, { pwd, roles });
  print(`app user ${user}: updated`);
} else {
  admin.createUser({ user, pwd, roles });
  print(`app user ${user}: created`);
}
