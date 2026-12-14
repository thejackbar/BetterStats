export default {
  version: 'v9.172.14',
  date: '2026-12-11',
  // Above v9.172.13's sortKey (2026-12-11T15:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-11T16:00:00Z',
  title: 'Two new template variables for the person who signed the club up for its trial',
  items: [
    '{{trial_signup_name}} prints the first and last name of the person who signed the club up for its trial, and {{trial_signup_email}} prints their email address. They are in the variable list in the template editor.',
    'They name the person who started the trial, so an email to the club\'s President or to every contact still says who signed up. {{name}} and {{email}} stay the recipient\'s own.',
    'For a club that registered itself it is the person who filled in the sign-up form. For a club set up by a super admin it is the Primary Club Admin. A club with no BetterCricket account prints nothing for both.',
  ],
}
