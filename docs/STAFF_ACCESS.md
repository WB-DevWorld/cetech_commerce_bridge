# Staff Access: who may do what

Menu: Commerce Bridge, Shops, **Staff Access** (`/desk/staff-access`). For administrators (the role System Manager) only, because whoever can give rights can give them to themselves.

## Changing somebody's access

1. Press the person's name.
2. **Companies**: tick the companies they work for. With none ticked they see every company. The company ticked first is filled in on their new records. In the PIM the limit goes by the owner of the goods: a product that another company owns and a ticked company only sells is not seen, so whoever prepares products for several companies needs each of them ticked.
3. **Profiles**: tick what the person really does, not their title. With several profiles they may do everything that any of them allows.
4. Read **What changes**, then press **Save the access of ...**. It holds from the next page they open.

To make somebody an administrator, tick System Administrator. To take all access away, open the full form of the login and untick Enabled. When an employee leaves, set the employee record to Left: ERPNext then switches the login off.

## What the page says before you save

- **May do from now on** and **May not do any more**: the main kinds of work, read from the permission rules of this site.
- **One person should not do both**: two kinds of work that are safer with two people, such as ordering goods and paying for them. You can save all the same.
- **Until now the access was given by hand**: the first profile removes every role that was ticked by hand. Roles that no chosen profile holds are gone. Keep the list under The roles behind it if you may want them back.
- **Partly empty on this site**: once a site has one permission rule of its own for a kind of record, ERPNext's standard rules for it no longer count, and a profile can lack what its name promises. `missing_rules.py` in CETECH-ERPNext (`erpnext/staff/`) adds what is missing.

## What it does by itself

- An active employee always gets the profile Employee Self-Service where the site has it, and is kept to their own employee record, unless one of their profiles is for HR. Without that limit the role Employee can read colleagues' records.
- It refuses: Administrator; a login with an API key (another system may use it); no profile at all; a change to a person whom somebody else changed since the page was opened; and taking the role from the last administrator beside the login Administrator.
- It keeps nobody newly to a company while the box Owning business on Item counts as a limit (Ignore User Permissions is not ticked on it): such a login could neither find nor sell goods that another company owns. `receipts/receipt_templates.py <site> --apply` of CETECH-ERPNext ticks it.
- It leaves a User Permission that was made for one kind of record only, and every limit that is not a company or the person's own record, such as a warehouse.

## Where it is kept

Nothing is kept by the page. Role Profiles stand on the User, companies are User Permissions, and the Permission Log says who changed what and when.

The list of kinds of work and risky pairs is in `staff_access/rules.py` and, for the scripts, in `erpnext/staff/role_profiles.py` of CETECH-ERPNext. Change both.
