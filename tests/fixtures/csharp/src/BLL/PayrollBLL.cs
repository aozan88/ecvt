namespace Demo.BLL
{
    public interface IPayrollBLL
    {
        Task<Calc> GrossToNet(int periodId);
    }

    public class PayrollBLL : IPayrollBLL
    {
        public async Task<Calc> GrossToNet(int periodId)
        {
            var c = new Calc();
            c.Ssi = CalcSsiBase(c.Gross);
            c.Tax = this.CalcIncomeTax(c.Gross - c.Ssi);
            return c;
        }

        public decimal CalcSsiBase(decimal gross)
        {
            var ceiling = 7.5m * MinWage();
            return Math.Min(gross, ceiling);
        }

        protected virtual decimal CalcIncomeTax(decimal taxBase) { return taxBase * 0.15m; }

        private decimal MinWage() => 100m;

        public decimal Unused(decimal x) { return x; }
    }
}
