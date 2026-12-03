// Small disclaimer on every page: the demo brand is made up.
export default function Footer({ dark = false }: { dark?: boolean }) {
  return (
    <footer style={{ padding: '16px 32px 20px', textAlign: 'center', fontSize: 12, color: dark ? 'var(--on-navy)' : 'var(--muted)' }}>
      NutriPunch is a fictional demo brand.
    </footer>
  )
}
