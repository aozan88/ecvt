using MediatR;

namespace Demo.Api.Controllers
{
    [Route("api/v1/[controller]")]
    [ApiController]
    public class PayrollController : ControllerBase
    {
        private readonly IMediator _mediator;

        public PayrollController(IMediator mediator) { _mediator = mediator; }

        [HttpPut]
        [Route("calculate")]
        [Authorize(Roles = "0001, 0002")]
        public async Task<IActionResult> Calculate(List<int> ids, int periodId)
        {
            var command = new CalculatePayrollCmd { Ids = ids, PeriodId = periodId };
            // await _mediator.Send(new ArchivePayrollCmd()); a comment calls nothing
            var result = await _mediator.Send(command);
            return Ok(result);
        }

        [HttpGet("{id:int}", Name = "GetPayroll")]
        public async Task<ActionResult<PayrollVm>> Get(int id) => Ok(await _mediator.Send(new GetPayrollQuery(id)));

        [HttpPost, Route("Preview")]
        public IActionResult Preview() { return Ok("{ not a brace } Archive("); }
    }
}
