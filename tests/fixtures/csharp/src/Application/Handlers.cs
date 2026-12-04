namespace Demo.Application.Features;

public class CalculatePayrollCmdHandler : IRequestHandler<CalculatePayrollCmd, PayrollVm>
{
    private readonly IPayrollBLL _bll;

    public async Task<PayrollVm> Handle(CalculatePayrollCmd request, CancellationToken ct)
    {
        var calc = await _bll.GrossToNet(request.PeriodId);
        return Map(calc);
    }

    private PayrollVm Map(Calc c) => new PayrollVm();
}

public class GetPayrollQueryHandler : IRequestHandler<GetPayrollQuery, PayrollVm>
{
    public Task<PayrollVm> Handle(GetPayrollQuery request, CancellationToken ct)
    {
        return Task.FromResult(Map(null));
    }

    private PayrollVm Map(Calc c) { return new PayrollVm(); }
}

public class ArchivePayrollCmdHandler : IRequestHandler<ArchivePayrollCmd, bool>
{
    public Task<bool> Handle(ArchivePayrollCmd request, CancellationToken ct) => Task.FromResult(Archive());

    private bool Archive() { return true; }
}
